"""Reproducible offline candidate. Do not overwrite either production head."""
import argparse
from collections import defaultdict

from train_post_intent import (
    DATA, MODEL_PATH, fit, metrics, post_score, read, save,
    threshold_from_training, training_samples,
)


def train():
    new = read(DATA / "post_intent_round3_train.json")["examples"]
    rows = training_samples() + new
    questions = {r["text"] for r in rows}
    if len(questions) != len(rows):
        raise ValueError("duplicate training question")
    pairs = defaultdict(list)
    for row in new:
        pairs[row["pair"]].append(row["label"])
    if any(sorted(labels) != ["other", "posts"] for labels in pairs.values()):
        raise ValueError("incomplete contrast pair")

    threshold, oof, new_oof = threshold_from_training(rows, new)
    candidate = fit(rows)
    candidate.update(version=3, threshold=threshold)
    previous = read(MODEL_PATH)

    def evaluate(items, model):
        return metrics(items, [post_score(row["text"], model) >= model["threshold"] for row in items])

    report = dict(training_rows=len(rows), new_rows=len(new), threshold=threshold,
                  previous_on_new=evaluate(new, previous), candidate_new_oof=new_oof,
                  candidate_all_oof=oof, regression={})
    for name in ("post_intent_holdout", "post_intent_followup_holdout",
                 "post_round2_blind", "post_round2_confirmation", "post_round2_challenge"):
        data = read(DATA / (name + ".json"))
        cases = data.get("examples") or [
            dict(text=r["text"], label="posts" if r["expectPosts"] else "other")
            for r in data["routes"]
        ]
        if questions.intersection(r["text"] for r in cases):
            raise ValueError("training and regression overlap")
        report["regression"][name] = dict(v2=evaluate(cases, previous), v3=evaluate(cases, candidate))
    return candidate, report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    model, report = train()
    output = DATA / "post_intent_results_v3.json"
    if args.check:
        if report != read(output):
            raise SystemExit("training report changed")
    else:
        save(output, report)
    print({k: v["correct"] for k, v in report.items() if k.endswith("oof") or k == "previous_on_new"})
    print({k: [r["correct"] for r in v.values()] for k, v in report["regression"].items()})
