"""Fit the resident post router and record before/after metrics on a separate split."""
import argparse
import hashlib
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MODULE / "src"))
from post_intent import MODEL_PATH, features, post_score

DATA = MODULE / "profiles/meal_ordering/eval"
TRAIN = DATA / "post_intent_train.json"
HOLDOUT = DATA / "post_intent_holdout.json"
REPORT = DATA / "post_intent_results_v2.json"
ROUND2 = DATA / "post_intent_round2_train.json"


def training_samples():
    files = (TRAIN, DATA / "post_intent_refinement.json", DATA / "post_intent_transfer.json", ROUND2)
    rows = [row for path in files for row in read(path)["examples"]]
    if len({row["text"] for row in rows}) != len(rows):
        raise ValueError("duplicate training question")
    pairs = {}
    for row in read(ROUND2)["examples"]:
        pairs.setdefault((row["scenario"], row["pair"]), []).append(row["label"])
    if any(sorted(labels) != ["other", "posts"] for labels in pairs.values()):
        raise ValueError("each contrast pair must contain one public-post request and one alternative")
    return rows


def training_folds(samples):
    # Keep both sides of every new contrast pair in the same held-out fold.
    # The old examples have no pair ids and are stratified by class and scenario.
    groups = Counter()
    assigned = {}
    folds = []
    for row in samples:
        pair = row.get("pair")
        bucket = (row["scenario"], "paired" if pair else row["label"])
        if pair is not None and pair in assigned:
            folds.append(assigned[pair])
            continue
        fold = groups[bucket] % FOLDS
        groups[bucket] += 1
        if pair is not None:
            assigned[pair] = fold
        folds.append(fold)
    return folds

EPOCHS = 140
STEP = 0.7
REGULARIZATION = 0.02
FOLDS = 4


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def fit(samples):
    vectors = [(features(row["text"]), int(row["label"] == "posts")) for row in samples]
    counts = Counter(token for vector, _ in vectors for token in vector)
    # Ignore accidental fragments that appear only once in the training split.
    weights = {token: 0.0 for token in sorted(counts) if counts[token] >= 2}
    vectors = [([(key, value) for key, value in vector.items() if key in weights], target)
               for vector, target in vectors]
    bias = 0.0
    for _ in range(EPOCHS):
        gradient = dict.fromkeys(weights, 0.0)
        total_error = 0.0
        for vector, target in vectors:
            margin = bias + sum(weights[key] * value for key, value in vector)
            error = 1 / (1 + math.exp(-margin)) - target
            total_error += error
            for key, value in vector:
                gradient[key] += error * value
        for key in weights:
            weights[key] -= STEP * (gradient[key] / len(vectors) + REGULARIZATION * weights[key])
        bias -= STEP * total_error / len(vectors)
    return {"version": 1, "bias": round(bias, 9),
            "weights": {key: round(weight, 9) for key, weight in weights.items()}}


def metrics(samples, predictions):
    counts = Counter()
    errors = []
    for row, predicted in zip(samples, predictions, strict=True):
        target = row["label"] == "posts"
        counts[(target, predicted)] += 1
        if target != predicted:
            errors.append({**row, "prediction": "posts" if predicted else "other"})
    tp, fp = counts[True, True], counts[False, True]
    tn, fn = counts[False, False], counts[True, False]
    return {"correct": tp + tn, "total": len(samples), "tp": tp, "fp": fp, "tn": tn, "fn": fn,
            "precision": round(tp / max(tp + fp, 1), 4), "recall": round(tp / max(tp + fn, 1), 4),
            "f1": round(2 * tp / max(2 * tp + fp + fn, 1), 4), "errors": errors}


def threshold_from_training(samples, new_rows):
    # Every training example receives a score from a model that did not see it.
    # Fixed order and stratification per scenario make retraining deterministic.
    folds = training_folds(samples)
    scores = [0.0] * len(samples)
    for fold in range(FOLDS):
        fold_model = fit([row for i, row in enumerate(samples) if folds[i] != fold])
        for i, row in enumerate(samples):
            if folds[i] == fold:
                scores[i] = post_score(row["text"], fold_model)
    # Prefer precision to avoid hijacking other Agent skills; break equivalent
    # scores in favour of the more conservative threshold.
    eligible = []
    for percent in range(50, 86):
        threshold = percent / 100
        result = metrics(samples, [score >= threshold for score in scores])
        eligible.append((result["precision"] >= 0.95, result["f1"], threshold, result))
    _, _, threshold, result = max(eligible, key=lambda item: item[:3])
    by_text = {row["text"]: score for row, score in zip(samples, scores, strict=True)}
    return threshold, result, metrics(new_rows, [by_text[row["text"]] >= threshold for row in new_rows])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="compare committed model and report without writing")
    args = parser.parse_args()
    previous = read(MODEL_PATH.with_name("post_intent_model.json"))
    supplemental = DATA / "post_intent_refinement.json"
    followup = DATA / "post_intent_followup_holdout.json"
    examples = training_samples()
    new_rows = read(ROUND2)["examples"]
    threshold, cross_validation, new_cross_validation = threshold_from_training(examples, new_rows)
    model = fit(examples)
    model.update(version=2, threshold=threshold)
    # All sample selection, fitting and threshold selection finish before this read.
    test = read(HOLDOUT)
    held = test["examples"]
    requested = test["requested_examples"]
    fresh = read(followup)["examples"]
    texts = [row["text"] for row in [*examples, *held, *requested, *fresh]]
    if len(texts) != len(set(texts)):
        raise ValueError("duplicate query in training, held-out or requested acceptance data")
    def digest(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def prediction(row, scoring_model):
        return post_score(row["text"], scoring_model) >= scoring_model["threshold"]

    def score_group(rows, scoring_model):
        return metrics(rows, [prediction(row, scoring_model) for row in rows])

    def requested_scores(scoring_model):
        return [{**r, "prediction": "posts" if prediction(r, scoring_model) else "other",
                 "score": round(post_score(r["text"], scoring_model), 4)} for r in requested]

    grouped = {}
    for row in held:
        grouped.setdefault(row["scenario"], []).append(row)
    report = {
        "recipe": "character unigram/bigram + shared intent indicators, L2 logistic regression, full-batch gradient descent on CPU",
        "seed": "deterministic; no shuffle or external model",
        "epochs": EPOCHS, "step": STEP, "l2": REGULARIZATION,
        "threshold": threshold, "training_rows": len(examples), "holdout_rows": len(held),
        "previous_training_rows": 72, "previous_semantic_only_rows_now_included": 20,
        "new_training_rows": len(new_rows),
        "new_training_sha256": digest(ROUND2),
        "previous_on_new_training_rows": score_group(new_rows, previous),
        "train_sha256": digest(TRAIN), "holdout_sha256": digest(HOLDOUT),
        "refinement_sha256": digest(supplemental), "fresh_holdout_sha256": digest(followup),
        "prior_runs": "post_intent_experiments.json",
        "evaluation_note": "第一次32题、第二次16题均已用于排障；此处两个结果属于固定回归，原始首次结果见实验记录。",
        "training_four_fold_out_of_fold": cross_validation,
        "new_rows_four_fold_out_of_fold": new_cross_validation,
        "no_post_tool_baseline": metrics(held, [False] * len(held)),
        "explicit_post_word_baseline": metrics(held, [bool(re.search("帖子|贴子|原帖", r["text"])) for r in held]),
        "heldout_regression": score_group(held, model),
        "by_scenario": {scenario: score_group(rows, model) for scenario, rows in grouped.items()},
        "second_split_no_post_tool_baseline": metrics(fresh, [False] * len(fresh)),
        "second_split_regression": score_group(fresh, model),
        "requested": requested_scores(model),
        "scope": "人工构造的小规模同分布留出只估计是否搜帖的二分类能力。四句原始需求单列。此分数不衡量帖子的相关性、真实性或可见权限，不代表线上住户表现。模型拟合不使用帖子正文、住户身份或运营数据库，也不调用外部模型。",
    }
    if args.check:
        if read(MODEL_PATH) != model or read(REPORT) != report:
            raise SystemExit("model/report differ from deterministic retraining")
    else:
        save(MODEL_PATH, model)
        save(REPORT, report)
    print(json.dumps({key: report[key] for key in ("training_rows", "threshold", "heldout_regression", "second_split_regression", "requested")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
