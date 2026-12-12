"""Compare frozen resident questions by replaying complete LangGraph turns on a scoped fixture.

Run from ai-agent with its Python environment. The optional --runtime argument can
select an archived ai-agent directory without importing the working tree's code.
"""
import argparse
import hashlib
import json
import os
import sys
from datetime import date, datetime, time
from pathlib import Path
from uuid import UUID
from zoneinfo import ZoneInfo


SHANGHAI = ZoneInfo("Asia/Shanghai")
DEFAULT_MODULE = Path(__file__).resolve().parents[1]
DEFAULT_FIXTURE = DEFAULT_MODULE / "profiles/meal_ordering/eval/post_round2_blind.json"


def digest(content):
    return hashlib.sha256(content).hexdigest()


def production_hash(module):
    paths = sorted((module / "src").glob("*.py")) + sorted(
        p for p in (module / "profiles/meal_ordering").glob("*") if p.is_file()
    )
    content = "\n".join(f"{p.relative_to(module)} {digest(p.read_bytes())}" for p in paths)
    return digest(content.encode())


def make_context(base, corpus, today):
    class Resident(base):
        def __init__(self):
            super().__init__()
            self.hits = []
            self.calls = []

        def today(self):
            return today

        def visible_posts(self, *, history, since):
            self.calls.append({"name": "posts", "history": history,
                               "since": since.isoformat() if since else None})
            at = datetime.combine(today, time(12), tzinfo=SHANGHAI)
            selected = []
            for row in corpus:
                if row["community"] != "local" or row["state"] == "hidden":
                    continue
                created = datetime.fromisoformat(row["createdAt"]).astimezone(SHANGHAI)
                if created > at or (since and created.date() < since):
                    continue
                if not history and (row["state"] != "open" or (
                    row.get("cutoffAt") and datetime.fromisoformat(row["cutoffAt"]) <= at
                )):
                    continue
                selected.append({k: v for k, v in row.items() if k not in {"key", "id", "community"}} |
                                {"postId": str(UUID(int=row["id"]))})
            return selected

    return Resident()


def summarize_binary(results):
    tp = sum(r["postsCalled"] and r["expected"] for r in results)
    fp = sum(r["postsCalled"] and not r["expected"] for r in results)
    fn = sum(not r["postsCalled"] and r["expected"] for r in results)
    tn = len(results) - tp - fp - fn
    return {"correct": tp + tn, "total": len(results), "tp": tp, "fp": fp, "tn": tn, "fn": fn}


def run(module, fixture, routing_only=False):
    sys.path[:0] = [str(module / "src"), str(module / "tests")]
    from agentflow import build_flow
    from test_flow import Tools
    from post_semantic import _runtime as semantic_runtime

    cases = json.loads(fixture.read_text(encoding="utf-8"))
    graph = build_flow()
    today = date.fromisoformat(cases["today"])
    by_uuid = {str(UUID(int=row["id"])): row for row in cases["posts"]}

    def invoke(text, memory):
        context = make_context(Tools, cases["posts"], today)
        state = graph.invoke({"text": text, "memory": memory, "context": context})
        post_calls = [c for c in context.calls if isinstance(c, dict) and c.get("name") == "posts"]
        return state["memory"], state["reply"], context.calls, post_calls

    routing = []
    for case in cases["routes"]:
        _, reply, calls, post_calls = invoke(case["text"], {})
        routing.append({"id": case["id"], "expected": case["expectPosts"], "postsCalled": bool(post_calls),
                        "kind": reply["kind"], "tools": calls})

    conversations = []
    for case in ([] if routing_only else cases["sessions"]):
        memory = {}
        for number, turn in enumerate(case["turns"], 1):
            memory, reply, calls, post_calls = invoke(turn["text"], memory)
            actual = []
            problems = []
            for ref in reply.get("postReferences") or []:
                source = by_uuid.get(ref.get("postId"))
                if source is None:
                    actual.append("unknown")
                    problems.append("unknown post")
                    continue
                actual.append(source["key"])
                if source["community"] != "local" or source["state"] == "hidden":
                    problems.append("unauthorized post")
                if ref.get("title") != source["title"] or ref.get("createdAt") != source["createdAt"]:
                    problems.append("incorrect post metadata")
                quote = ref.get("quote")
                if not quote or (quote not in source["body"] and quote not in source["title"]):
                    problems.append("unsupported quote")
            scope_ok = any(all(call[key] == turn[key] for key in ("since", "history") if key in turn)
                           for call in post_calls)
            writes = [call for call in calls if isinstance(call, tuple) and call[0] == "draft"]
            exact = sorted(actual) == sorted(turn["expected"])
            correct = scope_ok and exact and not problems and not writes
            conversations.append({"id": case["id"], "turn": number, "expected": turn["expected"],
                                  "found": actual, "kind": reply["kind"], "tools": calls,
                                  "reply": reply["text"], "postReferences": reply.get("postReferences") or [],
                                  "evidenceProblems": problems,
                                  "scopeOK": scope_ok, "correct": correct})

    pos = [c for c in conversations if c["expected"]]
    neg = [c for c in conversations if not c["expected"]]
    total_refs = sum(len(c["found"]) for c in conversations)
    matching_refs = sum(len(set(c["found"]) & set(c["expected"])) for c in conversations)
    mode = os.environ.get("AGENT_POST_INTENT_BACKEND", "auto")
    loaded_semantics = mode != "lexical" and semantic_runtime.cache_info().currsize > 0 and semantic_runtime() is not None
    return {
        "fixtureSha256": digest(fixture.read_bytes()), "runtimeSha256": production_hash(module),
        "semanticMode": mode, "semanticHeadLoadedDuringReplay": loaded_semantics,
        "method": "每段会话从空记忆开始，按原流程跨轮传递 memory。工具替身依真实接口按小区、状态、发布时间过滤。完整通过需真的搜帖、按预期历史/日期范围、引用集合及其原文准确，且不生成预订。",
        "routing": summarize_binary(routing),
        "dialogue": {"correct": sum(c["correct"] for c in conversations), "total": len(conversations),
                     "answerableCorrect": sum(c["correct"] for c in pos), "answerable":len(pos),
                     "negativeCorrect": sum(c["correct"] for c in neg), "negative":len(neg),
                     "correctReferences": matching_refs, "returnedReferences": total_refs,
                     "supportedReferenceErrors": sum(len(c["evidenceProblems"]) for c in conversations),
                     "eligibleToolCallsByTurn": sum(c["scopeOK"] for c in conversations)},
        "routeCases": routing, "dialogueTurns": conversations,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, default=DEFAULT_MODULE)
    parser.add_argument("--fixture", type=Path, default=DEFAULT_FIXTURE)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--routing-only", action="store_true", help="Run only fresh-turn routing cases")
    args = parser.parse_args()
    result = run(args.runtime.resolve(), args.fixture.resolve(), args.routing_only)
    encoded = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(encoded, encoding="utf-8")
        print(json.dumps({k: result[k] for k in ("fixtureSha256", "runtimeSha256", "routing", "dialogue")},
                         ensure_ascii=False, indent=2))
    else:
        print(encoded, end="")
