"""Calibrate the frozen post-intent heads using training folds only.

Run from ai-agent with the pinned local BGE snapshot available:
    .venv/bin/python eval/train_post_intent.py --check
    .venv/bin/python eval/train_post_semantic.py --check
    .venv/bin/python eval/calibrate_post_agreement.py --check

Replay any frozen routing policy through the same resident dialogue entry point:
    AGENT_POST_ROUTER_VERSION=v1 .venv/bin/python eval/evaluate_post_dialogues.py
    AGENT_POST_ROUTER_VERSION=v2 .venv/bin/python eval/evaluate_post_dialogues.py
    AGENT_POST_ROUTER_VERSION=agreement .venv/bin/python eval/evaluate_post_dialogues.py
The independent evaluation and training folds report different quantities.
"""
import argparse
import hashlib
import json

import numpy as np
from sklearn.linear_model import LogisticRegression

from train_post_intent import DATA, FOLDS, MODEL_PATH, ROUND2, TRAIN, fit, metrics, post_score, read, save, training_folds, training_samples
from post_semantic import HEAD_PATH, STRONG_V2_MARGIN, load_encoder

REPORT = DATA / "post_routing_agreement_results.json"
MAX_FALSE_POSITIVE_RATE = 0.06


def score_folds(samples, vectors, labels, groups, eligible, old_counts, models):
    score = np.zeros((len(samples), 4))
    for group in sorted(set(groups[eligible])):
        mask = eligible & (groups != group)
        test = eligible & (groups == group)
        for col, (lex_limit, sem_limit, head) in enumerate([(old_counts[0], old_counts[1], models[1]), (len(samples), len(samples), models[3])]):
            indices = np.arange(len(samples))
            lr = fit([samples[i] for i in indices[mask & (indices < lex_limit)]])
            fit_sem = mask & (indices < sem_limit)
            clf = LogisticRegression(C=head["C"], max_iter=1000, tol=1e-8).fit(vectors[fit_sem], labels[fit_sem])
            score[test, col * 2] = [post_score(samples[i]["text"], lr) for i in indices[test]]
            score[test, col * 2 + 1] = clf.decision_function(vectors[test])
    return score


def predict(scores, lex, sem):
    return (scores[:, 0] >= lex) | ((scores[:, 0] > 0) & (scores[:, 1] >= sem))


def previous_votes(scores, models):
    old = predict(scores[:, :2], models[0]["threshold"], models[1]["margin_threshold"])
    new = predict(scores[:, 2:], models[2]["threshold"], models[3]["margin_threshold"])
    return old, new


def agreement(scores, models, thresholds):
    old, new = previous_votes(scores, models)
    result = old & new
    if thresholds is not None:
        result |= predict(scores[:, 2:], *thresholds)
    return result


def select(scores, target, models):
    old, new = previous_votes(scores, models)
    budget = min(int(np.sum(old & ~target)), int(np.sum(~target) * MAX_FALSE_POSITIVE_RATE))
    best, choice = None, None
    for lex_step in range(64, 102, 2):
        for sem_step in range(-2, 45, 2):
            lex, sem = lex_step / 100, sem_step / 10
            votes = (old & new) | predict(scores[:, 2:], lex, sem)
            fp = int(np.sum(votes & ~target))
            if fp > budget:
                continue
            tp = int(np.sum(votes & target))
            new_fp = int(np.sum(votes & ~target & ~old))
            score = (tp, -new_fp, -fp, lex, sem)
            if best is None or score > best:
                choice, best = (lex, sem), score
    # A fold may have too few negatives to admit any expansion.
    return choice


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    check = parser.parse_args().check
    samples = training_samples()
    paths = [MODEL_PATH.with_name("post_intent_model.json"), HEAD_PATH.with_name("post_semantic_head.json"), MODEL_PATH, HEAD_PATH]
    models = [read(path) for path in paths]
    old_lex = len(read(TRAIN)["examples"]) + len(read(DATA / "post_intent_refinement.json")["examples"])
    old_counts = (old_lex, old_lex + len(read(DATA / "post_intent_transfer.json")["examples"]))
    target = np.array([row["label"] == "posts" for row in samples])
    groups = np.array(training_folds(samples))
    all_rows = np.ones(len(samples), dtype=bool)
    vectors = load_encoder().encode([r["text"] for r in samples], normalize_embeddings=True, show_progress_bar=False).astype("float64")
    scores = score_folds(samples, vectors, target, groups, all_rows, old_counts, models)
    thresholds = select(scores, target, models)
    if thresholds != (1.0, STRONG_V2_MARGIN):
        raise SystemExit(f"selected thresholds {thresholds} differ from the frozen serving candidate")
    old, new = previous_votes(scores, models)
    combined = agreement(scores, models, thresholds)
    nested = np.zeros(len(samples), dtype=bool)
    nested_config = []
    for fold in range(FOLDS):
        inner = groups != fold
        inner_scores = score_folds(samples, vectors, target, groups, inner, old_counts, models)
        selected = select(inner_scores[inner], target[inner], models)
        nested_config.append(list(selected) if selected is not None else None)
        nested[~inner] = agreement(scores[~inner], models, selected)

    routes = {"v1": old, "v2": new, "intersection": old & new, "agreement": combined, "nested_agreement": nested,
              "alternative_thresholds_086_04": predict(scores[:, 2:], 0.86, 0.4),
              "v1_lexical": scores[:, 0] >= models[0]["threshold"], "v2_lexical": scores[:, 2] >= models[2]["threshold"]}
    routes["agreement_lexical"] = routes["v1_lexical"] & routes["v2_lexical"]

    def group(rows):
        subset = [row for i, row in enumerate(samples) if rows[i]]
        return {key: metrics(subset, predictions[rows]) for key, predictions in routes.items()}

    report = {
        "purpose": "旧权重、第一候选、最终双投票及对照均使用训练样本的折外预测，只比较是否搜帖。",
        "runtime_replay": {"command": "AGENT_POST_ROUTER_VERSION=<version> .venv/bin/python eval/evaluate_post_dialogues.py",
                           "versions": ["v1", "v2", "agreement"], "default": "agreement"},
        "samples": len(samples), "previous_training_rows": list(old_counts),
        "new_contrast_examples_sha256": hashlib.sha256(ROUND2.read_bytes()).hexdigest(),
        "model_sha256": {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in paths},
        "selected": {"require_both_votes": True, "strong_v2_semantic_margin": thresholds[1],
                     "v2_lexical_only_override": False, "max_oof_false_positive_rate": MAX_FALSE_POSITIVE_RATE},
        "selection": "分折时成组保留两侧问法。旧模型在其原训练行中重拟合，新模型在所有训练行中重拟合。阈值限制误搜不超过旧模型且不超过负例的6%，按召回数、新增误搜少、总误搜少、较高阈值依次选优。无法满足的内折只用两票一致。",
        "cost_on_training_folds": {
            "encoder_dimensions": len(models[3]["weights"]), "maximum_encodings_per_request": 1,
            "estimated_encoder_calls": {key: int(np.sum((scores[:, 2] > 0) & ~routes[key + "_lexical"]))
                                        for key in ("v1", "v2", "agreement")},
        },
        "nested_overrides": nested_config, "all_training_out_of_fold": group(all_rows),
        "new_pairs_out_of_fold": group(np.arange(len(samples)) >= old_counts[1]),
        "limitations": "交叉验证只用人工训练问句。嵌套值单独评估阈值选择策略，正则化强度沿用已训练分类头。首次独立盲评仅向开发者披露了误搜增多的趋势。"
    }
    if check:
        if read(REPORT) != report:
            raise SystemExit("training calibration differs from the saved agreement report")
    else:
        save(REPORT, report)
    print(json.dumps({key: {k: result[k] for k in ("correct", "total", "fp", "fn")} for key, result in report["all_training_out_of_fold"].items()}))


if __name__ == "__main__":
    main()
