"""Use one offline embedding to resolve candidate post-routing votes."""
import json
import os
import threading
from functools import lru_cache
from pathlib import Path

from pgknowledge import BGE_MODEL, BGE_REVISION


MODULE = Path(__file__).resolve().parents[1]
HEAD_PATH = MODULE / "profiles/meal_ordering/post_semantic_head_v2.json"
STRONG_V2_MARGIN = 0.2
_INIT_LOCK = threading.Lock()


# 这是判断“该不该查帖子”的可选语义模型。实际找哪篇原帖还要走 post_skill 和 post_search。
def load_encoder():
    # Only use a locally present directory for the pinned revision. Passing a
    # local path also prevents the hub from looking for a more recent config.
    from sentence_transformers import SentenceTransformer

    homes = (Path(os.environ.get("HF_HUB_CACHE", "~/.cache/huggingface/hub")).expanduser(),
             Path(os.environ.get("HF_HOME", "~/.cache/huggingface")).expanduser() / "hub",
             MODULE / ".runtime/hf/hub")
    # 同时锁定模型名与快照版本，只从本机已有目录加载，避免评估时换了编码器。
    relative = Path("models--" + BGE_MODEL.replace("/", "--")) / "snapshots" / BGE_REVISION
    for home in homes:
        snapshot = home / relative
        if (snapshot / "config.json").is_file():
            return SentenceTransformer(str(snapshot), device="cpu", local_files_only=True,
                                       trust_remote_code=False)
    raise FileNotFoundError("local pinned Chinese encoder snapshot is unavailable")


# 首次加载后缓存编码器和两版分类参数。缺包或缺快照时返回的 None 也会被缓存。
@lru_cache(maxsize=1)
def _runtime():
    try:
        current = json.loads(HEAD_PATH.read_text(encoding="utf-8"))
        previous = json.loads(HEAD_PATH.with_name("post_semantic_head.json").read_text(encoding="utf-8"))
        return load_encoder(), {"v1": previous, "v2": current}
    except (ImportError, OSError):
        # Core installations intentionally have no vector packages or cache.
        return None


# 向量的各维与对应权重相乘求和。strict=True 在两者维度不一致时报错，防止静默少算一些维度。
def _margin(head, vector):
    return head["bias"] + sum(w * float(x) for w, x in zip(head["weights"], vector, strict=True))


def semantic_posts(text, *, version, old_lexical_vote=False, new_lexical_vote=False):
    # 选择 lexical 时跳过语义补充。返回 False 表示这里没有额外支持票，调用方仍有其他判定路径。
    if os.environ.get("AGENT_POST_INTENT_BACKEND", "auto") == "lexical":
        return False
    # lru_cache alone allows two live requests to initialize the same 100MB+
    # encoder concurrently. Release the lock before doing any inference.
    # 锁只围住首次初始化所需的读取，不在下方推理时占用。这样并发首访也只需加载一次大模型文件。
    with _INIT_LOCK:
        runtime = _runtime()
    if runtime is None:
        return False
    encoder, heads = runtime
    vector = encoder.encode(text, normalize_embeddings=True, show_progress_bar=False)
    if version in ("v1", "v2"):
        head = heads[version]
        return _margin(head, vector) >= head["margin_threshold"]

    current = heads["v2"]
    current_margin = _margin(current, vector)
    # 先看新版语义信号是否足够强。未到强阈值时，再结合两版词法投票与各自的语义分数。
    if current_margin >= STRONG_V2_MARGIN:
        return True
    if not new_lexical_vote and current_margin < current["margin_threshold"]:
        return False
    previous = heads["v1"]
    return old_lexical_vote or _margin(previous, vector) >= previous["margin_threshold"]
