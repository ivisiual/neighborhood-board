"""Fit a local item-alias lexicon; calibrate productive terminal substitutions by held-out object."""
import argparse
import itertools
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from post_loan_match import loan_evidence

DATA = ROOT / "profiles/meal_ordering/eval/post_loan_pairs.json"
MODEL = ROOT / "profiles/meal_ordering/post_loan_entities.json"
REPORT = ROOT / "profiles/meal_ordering/eval/post_loan_training_result.json"


def fit(items, purposes, support):
    stems = defaultdict(set)
    for item in items:
        for a, b in itertools.combinations(item["names"], 2):
            if len(a) >= 3 and len(a) == len(b) and a[:-1] == b[:-1] and a[-1] != b[-1]:
                stems[tuple(sorted((a[-1], b[-1])))].add(a[:-1])
    suffixes = [list(pair) for pair in sorted(stems) if len(stems[pair]) >= support]
    return {"aliases": [item["names"] for item in items], "purposes": purposes, "suffixes": suffixes}


def leave_one_object_out(items, purposes, support):
    tp = fp = fn = tn = 0
    misses = []
    for heldout in items:
        model = fit([item for item in items if item != heldout], purposes, support)
        for name in heldout["names"]:
            request = name, None, False
            for candidate in heldout["names"] + heldout["confusable"]:
                if candidate == name:
                    continue
                positive = candidate in heldout["names"]
                _, matched = loan_evidence(request, candidate + "可外借", "用好归还。", model)
                if matched and positive:
                    tp += 1
                elif matched:
                    fp += 1
                    misses.append([name, candidate, "误引"])
                elif positive:
                    fn += 1
                    misses.append([name, candidate, "漏召回"])
                else:
                    tn += 1
    return {"support": support, "tp": tp, "fp": fp, "fn": fn, "tn": tn, "errors": misses}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="write fitted artifact and metrics")
    args = parser.parse_args()
    data = json.loads(DATA.read_text())
    items, purposes = data["items"], data["purposes"]
    runs = [leave_one_object_out(items, purposes, n) for n in (1, 2, 3, 4)]
    # Two distinct stems are the minimum evidence for a productive equivalence.
    # Keep the one-stem ablation in the report. Among admissible fits, prefer
    # fewer false citations, then more correct ones, then the stricter threshold.
    best = min(runs[1:], key=lambda r: (r["fp"], -r["tp"], -r["support"]))
    model = fit(items, purposes, best["support"])
    report = {"method": "人工同物/异物标签拟合别名索引。按物品整组留一校准中文后缀替换；候选需通过角色与原帖约束。用途短语单独标注，不计入物品留一成绩。",
              "itemGroups": len(items), "purposeGroups": len(purposes),
              "purposePhrases": sum(len(p["phrases"]) for p in purposes),
              "selectedMinDistinctStems": best["support"], "learnedSuffixes": model["suffixes"],
              "leaveOneObjectOut": [{k: v for k, v in run.items() if k != "errors"} for run in runs],
              "selectedErrors": best["errors"]}
    for path, artifact in ((MODEL, model), (REPORT, report)):
        output = json.dumps(artifact, indent=2, ensure_ascii=False) + "\n"
        if args.write:
            path.write_text(output)
        elif path.read_text() != output:
            raise SystemExit(f"{path.name} 与重训结果不一致")
    print(json.dumps({key: value for key, value in report.items() if key != "leaveOneObjectOut"}, ensure_ascii=False))
    print(json.dumps([{k: v for k, v in run.items() if k != "errors"} for run in runs], ensure_ascii=False))


if __name__ == "__main__":
    main()
