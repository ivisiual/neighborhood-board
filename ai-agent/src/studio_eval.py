"""Run versioned, synthetic cases in a disposable lab; retain only results."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from statistics import median
import tempfile
from zoneinfo import ZoneInfo


# 单轮检查不只核对一句话。即便回复文字合适，偷偷多执行一次创建草稿也会导致工具顺序检查失败。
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
    # failed 汇总未通过的检查名。空列表表示本轮满足这些断言，方便沿着失败项去看对应的追踪记录。
    return {"text": turn["text"], "expected": turn["kind"], "actual": reply["kind"],
            "ms": actual["trace"]["ms"], "failed": [k for k, v in tests.items() if not v],
            "citation": bool(turn.get("doc")), "tools": tools, "answer": reply["text"]}


def evaluate_intents(lab, path):
    """Run each scenario in a fresh conversation. Check the actual tool, not just the label."""
    allowed = {"idle": {"visible_posts"}, "sams": {"visible_posts"}, "posts": {"visible_posts"},
               "orders": {"my_orders"}, "offers": {"offers", "menu_history"},
               "meal_popularity": {"meal_popularity", "visible_posts"},
               "rule": {"search_rules", "list_rules"}, "decline": set()}
    rows = []
    # 同一用例的多句话使用同一个会话号。下一条用例换编号，避免继承刚才的候选列表。
    for index, case in enumerate(json.loads(path.read_text(encoding="utf8"))):
        read_only = True
        history = []
        for message in case["messages"]:
            today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
            answer = lab.chat(message, f"{path.stem.replace('_', '-')}-{index}")
            history.append(answer["trace"]["intent"])
            # 只读要求覆盖每一轮。&= 会保留之前的失败，即使最后一句没写入也不能把整组改成成功。
            read_only &= not answer["reply"].get("draft") and all(
                call["name"] != "create_draft" for call in answer["trace"]["tools"])
        # 这里取循环最后一次的结果，用最后一句来核对目标意图及实际调用的工具。
        trace = answer["trace"]
        expected, actual = case["expected"], trace["intent"]
        tools = [call["name"] for call in trace["tools"]]
        tool_ok = bool(tools) == bool(allowed[expected]) and set(tools) <= allowed[expected]
        if expected == "meal_popularity":
            tool_ok &= "meal_popularity" in tools
        row = {"messages": case["messages"], "expected": expected, "actual": actual, "tools": tools,
               "readOnly": read_only, "ok": actual == expected and tool_ok and read_only}
        # 从用例给的相对天数算出预期范围，再同工具追踪中的实参逐项比较，不能只看回复里有日期。
        if "prior" in case:
            row.update(expectedPrior=case["prior"], prior=history[:-1])
            row["ok"] &= row["prior"] == row["expectedPrior"]
        if "days" in case:
            start, end = [(today + timedelta(days=-today.weekday() if n == "week" else n)).isoformat()
                          for n in case["days"]]
            row["expectedScope"] = {"start": start, "end": end, "slot": case["slot"]}
            observed = [call.get("scope") for call in trace["tools"] if call["name"] == "meal_popularity"]
            row["scope"] = observed[0] if len(observed) == 1 else None
            row["ok"] &= row["scope"] == row["expectedScope"]
        rows.append(row)
    return {"total": len(rows), "passed": sum(r["ok"] for r in rows), "rows": rows}


def evaluate(profile, encoder, *, output=None):
    from studio import Lab, ROOT
    folder = ROOT / "profiles" / profile / "eval"
    scripts = json.loads((folder / "cases.json").read_text(encoding="utf8"))["scripts"]
    rows = []
    intents = {}
    # 单独用临时目录创建实验环境，避免工作台里手工上传的知识和偏好改变评测结果。
    with tempfile.TemporaryDirectory() as temp:
        item = Lab(Path(temp), profile, encoder)
        try:
            for suite in ("intent_blind", "intent_holdout", "intent_validation", "intent_sales", "intent_rounds"):
                path = folder / (suite + ".json")
                if path.is_file():
                    intents[suite] = evaluate_intents(item, path)
            for script in scripts:
                for turn in script["turns"]:
                    session = turn.get("conversation", script["name"])
                    rows.append(check(turn, item.chat(turn["text"], session)))
            # Evaluate retrieval separately from routing, on this exact encoder.
            # 直接对知识库提问可以单独排查召回。没有证据的用例期望首条结果也不存在。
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
    # 主表按每条 failed 是否为空计数，意图场景另有统计。看报告时要分清各自的分母。
    result = {"at": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(timespec="seconds"),
            "backend": "BGE + 词项" if encoder else "词项", "total": len(rows),
            "passed": sum(not r["failed"] for r in rows), "median": round(median(r["ms"] for r in rows), 2),
            "rows": rows, "intents": intents}
    if output is not None:
        output.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = output / ("report-" + datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S%f") + ".json")
        # 先把完整 JSON 写入临时文件再替换目标，避免读报告的人恰好只读到前半份。
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
        temporary.replace(path)
    return result
