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


def load_encoder():
    # Only use a locally present directory for the pinned revision. Passing a
    # local path also prevents the hub from looking for a more recent config.
    from sentence_transformers import SentenceTransformer

    homes = (Path(os.environ.get("HF_HUB_CACHE", "~/.cache/huggingface/hub")).expanduser(),
             Path(os.environ.get("HF_HOME", "~/.cache/huggingface")).expanduser() / "hub",
             MODULE / ".runtime/hf/hub")
    relative = Path("models--" + BGE_MODEL.replace("/", "--")) / "snapshots" / BGE_REVISION
    for home in homes:
        snapshot = home / relative
        if (snapshot / "config.json").is_file():
            return SentenceTransformer(str(snapshot), device="cpu", local_files_only=True,
                                       trust_remote_code=False)
    raise FileNotFoundError("local pinned Chinese encoder snapshot is unavailable")


@lru_cache(maxsize=1)
def _runtime():
    try:
        current = json.loads(HEAD_PATH.read_text(encoding="utf-8"))
        previous = json.loads(HEAD_PATH.with_name("post_semantic_head.json").read_text(encoding="utf-8"))
        return load_encoder(), {"v1": previous, "v2": current}
    except (ImportError, OSError):
        # Core installations intentionally have no vector packages or cache.
        return None


def _margin(head, vector):
    return head["bias"] + sum(w * float(x) for w, x in zip(head["weights"], vector, strict=True))


def semantic_posts(text, *, version, old_lexical_vote=False, new_lexical_vote=False):
    if os.environ.get("AGENT_POST_INTENT_BACKEND", "auto") == "lexical":
        return False
    # lru_cache alone allows two live requests to initialize the same 100MB+
    # encoder concurrently. Release the lock before doing any inference.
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
    if current_margin >= STRONG_V2_MARGIN:
        return True
    if not new_lexical_vote and current_margin < current["margin_threshold"]:
        return False
    previous = heads["v1"]
    return old_lexical_vote or _margin(previous, vector) >= previous["margin_threshold"]
