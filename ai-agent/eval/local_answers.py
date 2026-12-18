"""Exercise real local generation on fixed, synthetic data, never on a resident DB."""
import json
from datetime import datetime
from zoneinfo import ZoneInfo
import sys
import tempfile
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from grounded_answer import allowed
from studio import Lab, offline_encoder


def cases():
    kb = json.loads((ROOT / "profiles/meal_ordering/eval/knowledge.json").read_text(encoding="utf8"))
    for q, doc, section in kb["sources"]:
        yield "meal_ordering", q, doc, section
    for q, doc in [
        ("到了取餐点找不到人怎么办？", "pickup_handoff"),
        ("社区公约总则", "community_charter"),
        ("没勾匿名，邻居能看到我的名字吗？", "community_comments"),
        ("怎么取消订单？", "cancel"),
    ]:
        yield "meal_ordering", q, doc, None
    for q in kb["no_evidence"] + ["迟到一小时扣多少钱？", "我想吃麦当劳", "今晚有什么饭",
                                 "最近有人转租吗", "今天天气怎么样？", *kb["private"]]:
        yield "meal_ordering", q, None, None
    for q, doc in [("申请换货要准备什么", "exchange"), ("退货怎么预约上门取货", "returns"),
                   ("怎么取消换货申请", "cancel"), ("我的退款到账了吗", None)]:
        yield "after_sales", q, doc, None


def run():
    rows = []
    encoder = offline_encoder()
    with tempfile.TemporaryDirectory() as temp:
        labs = {}
        try:
            for i, (name, question, doc, section) in enumerate(cases()):
                if name not in labs:
                    labs[name] = Lab(temp, name, encoder)
                lab = labs[name]
                base = lab.chat(question, f"original-{i}")["reply"]
                data = lab.chat(question, f"local-{i}", generate=True)
                reply = data["reply"]
                gen = data["trace"]["generation"]
                refs = reply["citations"]
                ref = refs[0] if refs else {}
                same = refs == base["citations"] and reply["kind"] == base["kind"]
                linked = doc == ref.get("docId") and (section is None or section == ref.get("section"))
                changed = reply["text"].replace("\n", "") != base["text"].replace("\n", "")
                if doc:
                    ok = (linked and same and gen.get("tokens", 0) > 0 and ref
                          and allowed(reply["text"], ref["quote"]) and lab.kb.valid(lab.community, refs))
                else:
                    ok = linked and same and not changed and "prompt" not in gen
                rows.append(dict(question=question, expected=doc, actual=ref.get("docId"), kind=reply["kind"],
                                 mode=gen.get("mode"), source=ref.get("section"), before=base["text"], after=reply["text"],
                                 model=gen.get("model"), tokens=gen.get("tokens"), ms=gen.get("ms"),
                                 totalMs=data["trace"]["ms"], status=gen.get("status"), changed=changed, ok=bool(ok)))
        finally:
            for lab in labs.values():
                lab.kb.close()
    calls = [r for r in rows if r["expected"]]
    summary = dict(total=len(rows), passed=sum(r["ok"] for r in rows), expectedCalls=len(calls),
                   generated=sum(bool(r["tokens"]) for r in calls), changed=sum(r["changed"] for r in calls),
                   rejected=sum(r["mode"]=="rejected" for r in calls),
                   unchanged=sum(r["mode"]=="unchanged" for r in calls),
                   bypassed=sum(not r["expected"] and r["ok"] for r in rows),
                   medianTurnMs=median(r["totalMs"] for r in calls),
                   tokens=sum(r["tokens"] or 0 for r in calls),
                   backend="BGE" if encoder else "lexical")
    return {"summary":summary, "rows":rows, "at":datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(timespec="seconds")}


if __name__ == "__main__":
    report = run()
    content = json.dumps(report, ensure_ascii=False, indent=2)
    print(content)
    if report["summary"]["generated"] == report["summary"]["expectedCalls"]:
        folder = ROOT / ".runtime/studio"
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=folder, mode="w", encoding="utf8", delete=False) as f:
            f.write(content)
        Path(f.name).replace(folder / "local-answers.json")
    sys.exit(int(report["summary"]["total"] != report["summary"]["passed"]))
