"""Train and compare an offline BGE retrieval-intent head. Requires the vector extra."""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression

MODULE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MODULE / "src"))
from pgknowledge import BGE_MODEL, BGE_REVISION
from post_intent import MODEL_PATH, post_score
from post_semantic import HEAD_PATH, load_encoder
from train_post_intent import DATA, HOLDOUT, ROUND2, fit, metrics, read, save, training_folds, training_samples

REPORT = DATA / "post_semantic_results_v2.json"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    check = parser.parse_args().check
    train = training_samples()
    lexical = read(MODEL_PATH)
    encoder = load_encoder()
    encoder.eval()
    vectors = encoder.encode([r["text"] for r in train], normalize_embeddings=True,
                             show_progress_bar=False).astype("float64")
    labels = np.array([r["label"] == "posts" for r in train])
    folds = np.array(training_folds(train))
    lexical_cv = np.zeros(len(train))
    for fold in range(4):
        fit_rows = [row for row, selected in zip(train, folds, strict=True) if selected != fold]
        fold_model = fit(fit_rows)
        for i in np.flatnonzero(folds == fold):
            lexical_cv[i] = post_score(train[i]["text"], fold_model)
    def estimate(samples, lex_scores, margins, threshold, hybrid):
        predictions = [(lex >= lexical["threshold"] if hybrid else False)
                       or (lex > 0.0 and margin >= threshold) for lex, margin in zip(lex_scores, margins, strict=True)]
        return metrics(samples, predictions)

    options = []
    cv_margins = {}
    for c in (1, 10, 100):
        margins = np.zeros(len(train))
        for fold in range(4):
            model = LogisticRegression(C=c, max_iter=1000, tol=1e-8).fit(vectors[folds != fold], labels[folds != fold])
            margins[folds == fold] = model.decision_function(vectors[folds == fold])
        cv_margins[c] = margins
        for step in range(-9, 16):
            threshold = step / 10
            val = estimate(train, lexical_cv, margins, threshold, hybrid=True)
            # Precision matters when a tool choice could displace policy answers.
            options.append((val["precision"] >= 0.96, val["f1"], val["precision"], threshold, -c, val))
    _, _, _, threshold, minus_c, cv = max(options, key=lambda item: item[:5])
    c = -minus_c
    model = LogisticRegression(C=c, max_iter=1000, tol=1e-8).fit(vectors, labels)
    head = {"encoder": BGE_MODEL, "revision": BGE_REVISION, "C": c,
            "margin_threshold": threshold, "bias": round(float(model.intercept_[0]), 7),
            "weights": [round(float(w), 7) for w in model.coef_[0]]}

    # Fit and model selection are finished before loading the reporting splits.
    h = read(HOLDOUT)
    splits = {"first_32_regression": h["examples"], "second_16_regression": read(DATA / "post_intent_followup_holdout.json")["examples"],
              "requested": h["requested_examples"]}
    evaluation = {}
    for name, rows in splits.items():
        x = encoder.encode([r["text"] for r in rows], normalize_embeddings=True, show_progress_bar=False)
        margins = model.decision_function(x)
        lex = [post_score(r["text"], lexical) for r in rows]
        evaluation[name] = {"lexical": metrics(rows, [s >= lexical["threshold"] for s in lex]),
                            "semantic_only": estimate(rows, lex, margins, threshold, hybrid=False),
                            "combined": estimate(rows, lex, margins, threshold, hybrid=True)}
    new_rows = read(ROUND2)["examples"]
    new_indices = [i for i, row in enumerate(train) if row.get("pair")]
    if [train[i] for i in new_indices] != new_rows:
        raise ValueError("round-two pair rows differ from the recorded training order")
    new_cv = estimate(new_rows, lexical_cv[new_indices], cv_margins[c][new_indices], threshold, hybrid=True)
    previous_head = read(HEAD_PATH.with_name("post_semantic_head.json"))
    previous_lexical = read(MODEL_PATH.with_name("post_intent_model.json"))
    prior_lex = [post_score(r["text"], previous_lexical) for r in new_rows]
    prior_margins = vectors[new_indices] @ np.array(previous_head["weights"]) + previous_head["bias"]
    previous = metrics(new_rows, [s >= previous_lexical["threshold"] or
                       (s > 0.0 and m >= previous_head["margin_threshold"])
                       for s, m in zip(prior_lex, prior_margins, strict=True)])
    report = {"training_rows": len(train), "lexical_training_rows": len(train), "new_rows": len(new_rows),
              "previous_combined_on_new_examples_before_training": previous,
              "encoder": BGE_MODEL, "revision": BGE_REVISION, "C": c, "margin_threshold": threshold,
              "selection": "训练内四折的组合分类结果选择C和阈值，优先精确率达到0.96的候选。",
              "out_of_fold_training": cv, "new_rows_four_fold_out_of_fold": new_cv,
              "evaluation": evaluation, "limitations": "两批开发期间检查过的回归问句以及四条显式需求都不作为泛化成绩。语义模型只判断是否搜帖子，文档召回和证据由检索链路处理。"}
    if check:
        old = read(HEAD_PATH)
        if (any(abs(a-b) > 2e-5 for a,b in zip(old["weights"], head["weights"], strict=True))
                or abs(old["bias"]-head["bias"]) > 2e-5 or old["revision"] != head["revision"]
                or old["margin_threshold"] != threshold or old["C"] != c or read(REPORT) != report):
            raise SystemExit("model/report differ from local reproduction")
    else:
        save(HEAD_PATH, head)
        save(REPORT, report)
    print(json.dumps({"training_rows": len(train), "C": c, "margin_threshold": threshold, "cv": cv,
          "correct": {k: {k2: v2["correct"] for k2,v2 in v.items()} for k,v in evaluation.items()}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
