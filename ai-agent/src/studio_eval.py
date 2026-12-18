"""Run versioned, synthetic cases in a disposable lab; retain only results."""
from datetime import datetime, timezone
import json
from pathlib import Path
from statistics import median
import tempfile
from zoneinfo import ZoneInfo


def check(turn, actual):
    reply = actual["reply"]
    tools = [item["name"] for item in actual["trace"]["tools"]]
    citations = reply["citations"]
    tests = {
        "回复类型": reply["kind"] == turn["kind"],
        "工具顺序": tools == turn["tools"],
        "事件": reply.get("event") == turn["event"],
        "必需内容": all(t in reply["text"] for t in turn.get("contains", ())),
        "排除内容": not any(t in reply["text"] for t in turn.get("absent", ())),
        "份数": "qty" not in turn or reply.get("draft", {}).get("qty") == turn["qty"],
        "引用": (bool(citations) and citations[0]["docId"] == turn["doc"]) if turn.get("doc") else not citations,
    }
    return {"text": turn["text"], "expected": turn["kind"], "actual": reply["kind"],
            "ms": actual["trace"]["ms"], "failed": [k for k, v in tests.items() if not v],
            "citation": bool(turn.get("doc")), "tools": tools, "answer": reply["text"]}


def evaluate(profile, encoder, *, output=None):
    from studio import Lab, ROOT
    folder = ROOT / "profiles" / profile / "eval"
    scripts = json.loads((folder / "cases.json").read_text(encoding="utf8"))["scripts"]
    rows = []
    with tempfile.TemporaryDirectory() as temp:
        item = Lab(Path(temp), profile, encoder)
        try:
            for script in scripts:
                for turn in script["turns"]:
                    session = turn.get("conversation", script["name"])
                    rows.append(check(turn, item.chat(turn["text"], session)))
            # Evaluate retrieval separately from routing, on this exact encoder.
            if (folder / "knowledge.json").exists():
                from time import perf_counter
                suite = json.loads((folder / "knowledge.json").read_text(encoding="utf8"))
                for text, doc, section in suite["sources"] + [[q, None, None] for q in suite["no_evidence"]]:
                    start = perf_counter()
                    hits = item.kb.search(item.community, text)
                    hit = hits[0] if hits else {}
                    ok = hit.get("docId") == doc and hit.get("section") == section
                    rows.append({"text": text, "expected": section or "无依据", "actual": hit.get("section","无依据"),
                                 "ms": round((perf_counter()-start)*1000, 2), "retrieval": True,
                                 "citation": bool(doc), "failed": [] if ok else ["引用" if doc else "误召回"],
                                 "answer": hit.get("quote","")})
        finally:
            item.kb.close()
    result = {"at": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(timespec="seconds"),
            "backend": "BGE + 词项" if encoder else "词项", "total": len(rows),
            "passed": sum(not r["failed"] for r in rows), "median": round(median(r["ms"] for r in rows), 2),
            "rows": rows}
    if output is not None:
        output.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = output / ("report-" + datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S%f") + ".json")
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
        temporary.replace(path)
    return result
