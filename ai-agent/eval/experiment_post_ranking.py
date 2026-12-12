"""Offline experiment. Fit a small relevance head on frozen Chinese embeddings; never serve it."""
import json
from datetime import date
from pathlib import Path
import sys

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import LeaveOneGroupOut, cross_val_predict

from evaluate_post_search import ROOT, evaluate
from post_search import _grams, _norm, _published, _role_supported, is_historical_question, post_window
from post_semantic import load_encoder


DATA = ROOT / "profiles/meal_ordering/eval"


def ranker_features(query, title, body, vectors):
    terms = _grams(_norm(query))
    title_terms = _grams(_norm(title))
    full_terms = _grams(_norm(title + body))
    return [float(vectors[query] @ vectors[title]), float(vectors[query] @ vectors[title + "。" + body]),
            len(terms & title_terms) / max(len(terms), 1), len(terms & full_terms) / max(len(terms), 1)]


def eligible(query, row, today):
    since, end = post_window(query, today)
    historical = is_historical_question(query)
    if row["state"] not in (("open", "closed") if historical else ("open",)):
        return False
    day = _published(row["createdAt"])
    return day is not None and day <= end and (not since or day >= since) and _role_supported(
        _norm(query), _norm(row["title"]), _norm(row["body"]), row["category"], historical)


def main():
    training = json.loads((DATA / "post_ranking_train.json").read_text())
    suites = {name: json.loads((DATA / filename).read_text()) for name, filename in (
        ("original", "post_retrieval.json"), ("transfer", "post_retrieval_transfer.json"))}
    texts = {t for q, title, body, label in training for t in (q, title, title + "。" + body)}
    for suite in suites.values():
        texts.update(c["question"] for c in suite["cases"])
        for row in suite["posts"]:
            texts.update((row["title"], row["title"] + "。" + row["body"]))
    ordered = sorted(texts)
    encoder = load_encoder()
    vectors = dict(zip(ordered, encoder.encode(ordered, normalize_embeddings=True, show_progress_bar=False), strict=True))
    x = np.array([ranker_features(q, t, b, vectors) for q, t, b, _ in training])
    y = np.array([r[3] for r in training])
    groups = [r[0] for r in training]
    model = LogisticRegression(C=15, random_state=0, max_iter=3000)
    oof = cross_val_predict(model, x, y, groups=groups, cv=LeaveOneGroupOut(), method="predict_proba")[:, 1]
    # Select only on grouped training folds. Favor precision because every accepted result is shown as evidence.
    cutoffs = np.arange(.3, .96, .025)
    _, cutoff = max((int(((oof >= c) == y).sum()), c) for c in cutoffs if not ((oof >= c) & (y == 0)).any())
    model.fit(x, y)
    report = {"trainingPairs": len(y), "positive": int(y.sum()), "threshold": round(float(cutoff), 4),
              "leaveOneTopicOut": {"tp": int(((oof >= cutoff) & (y == 1)).sum()),
                                   "fp": int(((oof >= cutoff) & (y == 0)).sum())}}
    for name, suite in suites.items():
        predictions = []
        today = date.fromisoformat(suite["today"])
        for case in suite["cases"]:
            q = case["question"]
            ranked = []
            for row in suite["posts"]:
                if eligible(q, row, today):
                    features = ranker_features(q, row["title"], row["body"], vectors)
                    score = model.predict_proba([features])[0, 1]
                    if score >= cutoff:
                        ranked.append((score, row["postId"]))
            predictions.append([key for _, key in sorted(ranked, reverse=True)[:3]])
        report[name] = evaluate(suite["cases"], predictions)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
