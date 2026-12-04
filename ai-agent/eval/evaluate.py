"""Run the A04 offline retrieval acceptance sample; exit nonzero on regression."""

import argparse
import json
import os
import uuid
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from knowledge import KnowledgeStore, LEXICAL_THRESHOLD, seed_demo
from agent_profile import load_profile


def evaluate(store, cases, community="evaluation-community", backend="sqlite-lexical", threshold=LEXICAL_THRESHOLD):
    seed_demo(store, community)
    wrong = []
    hits = 0
    for question, doc_id, *section in cases["supported"]:
        results = store.search(community, question)
        top = results[0] if results else None
        actual = top["docId"] if top else None
        right_section = not section or (top and top["section"] == section[0])
        if actual == doc_id and right_section and store.valid(community, results):
            hits += 1
        else:
            error = {"question": question, "expected": doc_id, "actual": actual}
            if section:
                error.update(expected_section=section[0], actual_section=top["section"] if top else None)
            wrong.append(error)
    rejected = 0
    rejected_indices = set()
    for index, question in enumerate(cases["unsupported"]):
        if store.search(community, question):
            wrong.append({"question": question, "expected": "no_evidence"})
        else:
            rejected += 1
            rejected_indices.add(index)
    before = store.search(community, "订单怎么取消")
    store.withdraw(community, "cancel", 1)
    after = store.search(community, "订单怎么取消")
    withdrawn = bool(before) and not store.valid(community, before) and all(c["docId"] != "cancel" for c in after)
    result = {"backend": backend, "threshold": threshold,
            "source_top1": {"passed": hits, "total": len(cases["supported"])},
            "no_evidence": {"passed": rejected, "total": len(cases["unsupported"])},
            "withdrawal_effective": withdrawn, "errors": wrong}
    if "unsupported_groups" in cases:
        result["no_evidence_by_group"] = {
            group: {"passed": len(rejected_indices.intersection(indices)), "total": len(indices)}
            for group, indices in cases["unsupported_groups"].items()
        }
    return result


def main():
    parser = argparse.ArgumentParser(description="A04 知识检索评测，同一组题覆盖两个检索后端")
    parser.add_argument("--suite", choices=("a04", "diagnostic", "holdout", "resident"), default="a04",
                        help="resident 检查住户问题的具体引用章节；diagnostic 和 holdout 仅报告")
    parser.add_argument("--backend", choices=("sqlite", "pgvector"), default="sqlite")
    parser.add_argument("--threshold", type=float,
                        help="覆盖 pgvector 余弦相似度阈值；SQLite 使用固定词法阈值")
    args = parser.parse_args()
    profile = load_profile("meal_ordering")
    if args.suite == "resident":
        path = Path(__file__).resolve().parents[1] / "profiles/meal_ordering/eval/knowledge.json"
        resident = json.loads(path.read_text(encoding="utf-8"))
        cases = {"supported": resident["sources"], "unsupported": resident["no_evidence"]}
    else:
        filename = {"a04": "faq_cases.json", "diagnostic": "faq_diagnostic.json", "holdout": "faq_final.json"}[args.suite]
        cases = json.loads(Path(__file__).with_name(filename).read_text(encoding="utf-8"))
    community = "knowledge-eval-" + uuid.uuid4().hex
    if args.backend == "pgvector":
        from pgknowledge import BGE_THRESHOLD, MIN_QUERY_COVERAGE, PostgresKnowledgeStore
        dsn = os.environ.get("AGENT_TEST_PG_DSN")
        if not dsn:
            parser.error("pgvector 评测需要 AGENT_TEST_PG_DSN 指向专用的临时测试库")
        threshold = args.threshold if args.threshold is not None else BGE_THRESHOLD
        store = PostgresKnowledgeStore(dsn, threshold=threshold, lexicon=profile.lexicon)
        store.install_schema()
        try:
            result = evaluate(store, cases, community, "pgvector-bge", threshold)
            result["minimum_query_coverage"] = MIN_QUERY_COVERAGE
        finally:
            with store.connect() as conn:
                conn.execute("DELETE FROM agent_knowledge.passage WHERE community=%s", (community,))
                conn.execute("DELETE FROM agent_knowledge.rule WHERE community=%s", (community,))
    else:
        if args.threshold is not None:
            parser.error("--threshold 仅用于 pgvector 评测")
        store = KnowledgeStore(":memory:", lexicon=profile.lexicon)
        try:
            result = evaluate(store, cases, community)
        finally:
            store.close()
    result["suite"] = args.suite
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.suite == "resident":
        return not result["errors"] and result["withdrawal_effective"]
    if args.suite != "a04":
        return True
    return (result["source_top1"]["passed"] >= 18 and result["no_evidence"]["passed"] == 10
            and result["withdrawal_effective"])


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
