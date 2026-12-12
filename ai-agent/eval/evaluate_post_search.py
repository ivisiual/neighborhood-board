"""Evaluate extracted post references separately from the trained intent classifier."""
import json
import sys
import argparse
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from post_search import answer_posts


def evaluate(cases, predictions):
    positives = negatives = hits = refused = exact = correct_refs = total_refs = 0
    failures = []
    for case, actual in zip(cases, predictions, strict=True):
        wanted = set(case["relevant"])
        returned = set(actual)
        if wanted:
            positives += 1
            hits += bool(actual and actual[0] in wanted)
        else:
            negatives += 1
            refused += not actual
        correct_refs += len(returned & wanted)
        total_refs += len(actual)
        if returned == wanted and len(returned) == len(actual):
            exact += 1
        else:
            failures.append(dict(question=case["question"], expected=sorted(wanted), actual=actual))
    return {"top1OnAnswerable": [hits, positives], "correctlyEmpty": [refused, negatives],
            "correctReferencesAt3": [correct_refs, total_refs], "exactReferenceSet": [exact, len(cases)],
            "failures": failures}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=("original", "transfer"), default="original")
    options = parser.parse_args()
    filename = "post_retrieval_transfer.json" if options.suite == "transfer" else "post_retrieval.json"
    data = json.loads((ROOT / "profiles/meal_ordering/eval" / filename).read_text())
    cases = data["cases"]
    today = date.fromisoformat(data["today"])
    predictions = [[r["postId"] for r in answer_posts(
        case["question"], data["posts"], today=today)[1]] for case in cases]
    report = {
        "fixture": "人工构造的可见帖、反向意图、关帖和时间边界；用于检索回归，不估计线上准确率。",
        "suite": options.suite, "posts": len(data["posts"]), "date": data["today"],
        "noPostRetrievalBaseline": evaluate(cases, [[] for _ in cases]),
        "postRetrieval": evaluate(cases, predictions),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return bool(report["postRetrieval"]["failures"])


if __name__ == "__main__":
    raise SystemExit(main())
