"""Fit the resident post router and record before/after metrics on a separate split."""
# 阅读路线｜从 main 看全程，再分开读 fit（学权重）、threshold_from_training（选分界线）、metrics（查错题）。
# 本脚本训练一个小型二分类器，只判断“是否值得查公开帖子”。它不训练对话大模型，也不判断帖子是否存在。
# 例如，“最近有人转租吗”应分类为 posts。“怎么发布转租帖”即使有相同关键词，也可能属于 other。
# 在 ai-agent 目录执行 .venv/bin/python eval/train_post_intent.py --check 可重新计算并核对结果，不写文件。
import argparse
import hashlib
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

# __file__ 是当前脚本所在位置。parents[0] 是 eval，parents[1] 是 ai-agent，可以由此定位同级的 src。
MODULE = Path(__file__).resolve().parents[1]
# 把 src 放到导入查找路径前面，离线训练与在线打分才能共用同一套 features，避免两边拆词方式不同。
sys.path.insert(0, str(MODULE / "src"))
from post_intent import MODEL_PATH, features, post_score

# TRAIN 等是标注数据，MODEL_PATH 是模型参数文件，REPORT 记录评测。HOLDOUT 不参与梯度更新。
DATA = MODULE / "profiles/meal_ordering/eval"
TRAIN = DATA / "post_intent_train.json"
HOLDOUT = DATA / "post_intent_holdout.json"
REPORT = DATA / "post_intent_results_v2.json"
ROUND2 = DATA / "post_intent_round2_train.json"


# JSON 里的每条记录至少要看 text（问句）、label（目标类别）、scenario（场景），新对照组还带 pair。
def training_samples():
    # 这里实际合并四份文件。即使某份文件名带 transfer，只要进了这个列表，本轮它就属于训练集。
    files = (TRAIN, DATA / "post_intent_refinement.json", DATA / "post_intent_transfer.json", ROUND2)
    # 双层推导式等价于先逐份打开文件，再把各自 examples 中的行依次放到一个列表里。
    rows = [row for path in files for row in read(path)["examples"]]
    # 集合会去重。如果唯一问句数少于总行数，说明有完全相同的文本，会让部分样例被重复计权。
    if len({row["text"] for row in rows}) != len(rows):
        raise ValueError("duplicate training question")
    # 把同场景同编号的问句放进一组。setdefault 第一次建立空列表，之后取已有列表并追加标签。
    pairs = {}
    for row in read(ROUND2)["examples"]:
        pairs.setdefault((row["scenario"], row["pair"]), []).append(row["label"])
    # 每一对必须恰好有两个相反标签，帮助模型学会区分措辞相似但业务目的不同的请求。
    if any(sorted(labels) != ["other", "posts"] for labels in pairs.values()):
        raise ValueError("each contrast pair must contain one public-post request and one alternative")
    return rows


# 折就是一组样本。假设有四折，轮流用其中三折训练、剩下一折检查，最终每条样本都有一次折外预测。
def training_folds(samples):
    # Keep both sides of every new contrast pair in the same held-out fold.
    # The old examples have no pair ids and are stratified by class and scenario.
    # groups 统计每个桶已分配多少组，assigned 记住每个对照编号分到了哪一折，folds 与原数据按位置一一对应。
    groups = Counter()
    assigned = {}
    folds = []
    for row in samples:
        pair = row.get("pair")
        # 新样本按场景和配对身份分桶。没有 pair 的旧样本按场景和标签分桶，让各折尽量包含不同类别。
        bucket = (row["scenario"], "paired" if pair else row["label"])
        # 同一对的第二句话跟第一句去同一折，防止拿几乎相同的另一句去训练，导致验证分数过于乐观。
        if pair is not None and pair in assigned:
            folds.append(assigned[pair])
            continue
        # % 取余使同一桶的编号依次为 0、1、2、3、0……固定文件与样本顺序即可复现分配。
        fold = groups[bucket] % FOLDS
        groups[bucket] += 1
        if pair is not None:
            assigned[pair] = fold
        folds.append(fold)
    return folds

# EPOCHS 是完整遍历训练集的次数，STEP 是每次更新走多远，REGULARIZATION 控制对过大权重的惩罚。
EPOCHS = 140
STEP = 0.7
REGULARIZATION = 0.02
FOLDS = 4


# 统一用 UTF-8 读取中文 JSON，返回普通的字典与列表。文件里的 examples 才是具体问句。
def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


# 保存时保留中文并缩进，便于人工对比权重和错题。只有没带 --check 的写入分支会调用这里。
def save(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


# 逻辑回归入门｜先把问句变成数字，再不断调整每个特征的权重，让目标类别的预测更接近标签。
def fit(samples):
    # features 生成稀疏字典。例如“转租”可贡献单字、双字和 @rental 等特征。标签 posts 转成 1，other 转成 0。
    vectors = [(features(row["text"]), int(row["label"] == "posts")) for row in samples]
    # 遍历字典时拿到键，每条问句的同一特征只计一次。因此 counts 统计包含它的样本数。
    counts = Counter(token for vector, _ in vectors for token in vector)
    # Ignore accidental fragments that appear only once in the training split.
    # 出现至少两次的特征才有可学习的权重。排序后统一从 0 开始，便于每次复算得到一致结果。
    weights = {token: 0.0 for token in sorted(counts) if counts[token] >= 2}
    # 提前删去没入选的键，只保留 (特征名, 特征值) 对，后面每轮都能直接用这一小组数据。
    vectors = [([(key, value) for key, value in vector.items() if key in weights], target)
               for vector, target in vectors]
    # bias 是所有句子共享的偏置。初始权重与偏置都为 0，所以第一次算出的 margin 为 0。
    bias = 0.0
    # 一次循环是一轮完整训练。所有样本先共用旧权重计算误差，整轮结束才一起更新，称为全批量梯度下降。
    for _ in range(EPOCHS):
        # 每轮将梯度清零。gradient 按特征汇总，total_error 汇总偏置的更新量。权重本身要继承上一轮的值。
        gradient = dict.fromkeys(weights, 0.0)
        total_error = 0.0
        for vector, target in vectors:
            # margin = 偏置 + 各特征的权重乘特征值之和。权重可正可负，分别把结果推向 posts 或 other。
            margin = bias + sum(weights[key] * value for key, value in vector)
            # 1/(1+exp(-margin)) 是 sigmoid，把任意实数映射到 0 和 1 之间。减去目标得到交叉熵对 margin 的导数。
            # 手算第一轮时，若标签是 posts，初始预测为 0.5，误差为 -0.5。若标签是 other，误差则为 +0.5。
            error = 1 / (1 + math.exp(-margin)) - target
            total_error += error
            # 每个出现的特征分到“误差 × 特征值”的梯度。比如特征值 0.8、误差 -0.5，本例给它贡献 -0.4。
            for key, value in vector:
                gradient[key] += error * value
        # 先算平均梯度，再加 L2 惩罚。减去负梯度会增大权重。惩罚项会把过大的正负权重往零拉。
        for key in weights:
            weights[key] -= STEP * (gradient[key] / len(vectors) + REGULARIZATION * weights[key])
        # 偏置对所有样本都生效，所以直接使用平均误差。此处没有对 bias 施加权重惩罚。
        bias -= STEP * total_error / len(vectors)
    # 保留九位小数以便输出稳定的 JSON。这里返回拟合参数，最后的版本号和决策阈值由 main 补上。
    return {"version": 1, "bias": round(bias, 9),
            "weights": {key: round(weight, 9) for key, weight in weights.items()}}


# 将“应该查帖吗”和“模型决定查帖吗”组成一对布尔值，一共只有四种组合。
def metrics(samples, predictions):
    counts = Counter()
    errors = []
    # strict=True 让样本数和预测数不一致时立刻报错，避免较长的一边被 zip 静默截断。
    for row, predicted in zip(samples, predictions, strict=True):
        target = row["label"] == "posts"
        counts[(target, predicted)] += 1
        # 用 **row 复制原始标注，再附上预测标签。看错误样本比只看总分更容易找到漏判原因。
        if target != predicted:
            errors.append({**row, "prediction": "posts" if predicted else "other"})
    # TP 正确查帖，FP 把别的任务拦去查帖，TN 正确交还其他技能，FN 漏掉应该查帖的问题。
    tp, fp = counts[True, True], counts[False, True]
    tn, fn = counts[False, False], counts[True, False]
    # 精确率看“决定查的里面有多少该查”，召回率看“所有该查的里面找回多少”。F1 综合二者。
    return {"correct": tp + tn, "total": len(samples), "tp": tp, "fp": fp, "tn": tn, "fn": fn,
            # 例如 TP=14、FP=0、FN=2，精确率 14/14，召回率 14/16。max(分母, 1) 处理没有正例的边界。
            "precision": round(tp / max(tp + fp, 1), 4), "recall": round(tp / max(tp + fn, 1), 4),
            "f1": round(2 * tp / max(2 * tp + fp + fn, 1), 4), "errors": errors}


# 模型输出的是分数。这里在训练数据内部选择多高的分数才触发查帖，不拿最终验收题反复试阈值。
def threshold_from_training(samples, new_rows):
    # Every training example receives a score from a model that did not see it.
    # Fixed order and stratification per scenario make retraining deterministic.
    # scores[i] 保存第 i 条样本的折外分数。先按原样本数分配空间，便于在不同折中按原位置写回。
    folds = training_folds(samples)
    scores = [0.0] * len(samples)
    for fold in range(FOLDS):
        # 当 fold=0，fit 只看第 1、2、3 折，然后用这个模型给第 0 折打分。四轮后每条都被预测过。
        fold_model = fit([row for i, row in enumerate(samples) if folds[i] != fold])
        for i, row in enumerate(samples):
            if folds[i] == fold:
                # 调用与业务侧共用的 post_score，入口条件不满足时也可能直接得到 0 分。
                scores[i] = post_score(row["text"], fold_model)
    # Prefer precision to avoid hijacking other Agent skills; break equivalent
    # scores in favour of the more conservative threshold.
    eligible = []
    # range 右端不包含 86，所以依次尝试 0.50 到 0.85，每次增加 0.01。刚好等于阈值也算 posts。
    for percent in range(50, 86):
        threshold = percent / 100
        result = metrics(samples, [score >= threshold for score in scores])
        # 候选项从左到右依次比较精确率是否至少 0.95、F1、阈值。最后的详细结果不参与比较。
        eligible.append((result["precision"] >= 0.95, result["f1"], threshold, result))
    # max 按元组从左到右比较。达标的优先，再挑 F1 高的，同分选更保守的高阈值。全未达标时也会选出一项。
    # 例如两项都达标且 F1 相同，阈值 0.64 会胜过 0.63。这样做是为了少把查菜单、问政策的请求误当成查帖。
    _, _, threshold, result = max(eligible, key=lambda item: item[:3])
    # 用问句找回新加入样本的折外分数，单独观察新题。它们也在训练池内，不能当成独立的最终测试集。
    by_text = {row["text"]: score for row, score in zip(samples, scores, strict=True)}
    return threshold, result, metrics(new_rows, [by_text[row["text"]] >= threshold for row in new_rows])


# 主流程｜读取旧模型作对照 → 用训练集选阈值 → 全量拟合 → 读取留出集评测 → 校验或写文件。
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    # store_true 使 --check 成为布尔开关。只读检查仍然执行拟合和评测，最后一步才决定是否写盘。
    parser.add_argument("--check", action="store_true", help="compare committed model and report without writing")
    args = parser.parse_args()
    # 旧模型用来比较，不会接着旧权重继续训练。fit 每次从零开始。
    previous = read(MODEL_PATH.with_name("post_intent_model.json"))
    supplemental = DATA / "post_intent_refinement.json"
    followup = DATA / "post_intent_followup_holdout.json"
    examples = training_samples()
    new_rows = read(ROUND2)["examples"]
    # 先用各折得到阈值和验证分数，再用全部训练样本训练最终模型。四个分折模型无需保存上线。
    threshold, cross_validation, new_cross_validation = threshold_from_training(examples, new_rows)
    model = fit(examples)
    # 阈值同权重一起写入模型，预测时要搭配使用。训练过程里没有把某一个固定数值硬编码为结论。
    model.update(version=2, threshold=threshold)
    # All sample selection, fitting and threshold selection finish before this read.
    # 分开读取固定回归题、用户提出的验收题和第二批留出题，以便在报告里分组展示。
    test = read(HOLDOUT)
    held = test["examples"]
    requested = test["requested_examples"]
    fresh = read(followup)["examples"]
    # 合并全部问句后检查是否有完全重复的原文。近义改写不一定会被这项检查发现，还需要人工检查划分。
    texts = [row["text"] for row in [*examples, *held, *requested, *fresh]]
    if len(texts) != len(set(texts)):
        raise ValueError("duplicate query in training, held-out or requested acceptance data")
    # 对数据文件原始字节取摘要，方便复查两次报告使用的样本文件是否一致，连空格变化也会影响它。
    def digest(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    # 把每个模型的分数和它自己的阈值比较，得到 True 或 False，再交给 metrics 统计。
    def prediction(row, scoring_model):
        # 以阈值 0.64 为例，0.64 会判为 posts，0.63 会判为 other。这个分数只用来选工具，和具体帖子有多相关无关。
        return post_score(row["text"], scoring_model) >= scoring_model["threshold"]

    # 对整组样本逐条预测，predictions 的先后顺序必须与 rows 一致。
    def score_group(rows, scoring_model):
        return metrics(rows, [prediction(row, scoring_model) for row in rows])

    # 单列用户原始例句的预测和分数。接近阈值的例子可以优先回看，检查是否有容易混淆的其他意图。
    def requested_scores(scoring_model):
        return [{**r, "prediction": "posts" if prediction(r, scoring_model) else "other",
                 "score": round(post_score(r["text"], scoring_model), 4)} for r in requested]

    # 将固定留出题按场景分组，从而看出错题集中在住房、团购还是其他类别。
    grouped = {}
    for row in held:
        grouped.setdefault(row["scenario"], []).append(row)
    # 报告同时记录训练方法、参数、样本规模、版本对照以及分组结果，读报告时先确认它评估的是哪批题。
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
        # 折外分数来自训练池内部。下面两组简单对照分别模拟“从不查帖”和“只有明说帖子才查”。
        "training_four_fold_out_of_fold": cross_validation,
        "new_rows_four_fold_out_of_fold": new_cross_validation,
        "no_post_tool_baseline": metrics(held, [False] * len(held)),
        "explicit_post_word_baseline": metrics(held, [bool(re.search("帖子|贴子|原帖", r["text"])) for r in held]),
        # 固定回归题可以发现改坏了哪些场景。用过它们分析问题之后，就不能再把它们当作完全陌生的新题。
        "heldout_regression": score_group(held, model),
        "by_scenario": {scenario: score_group(rows, model) for scenario, rows in grouped.items()},
        "second_split_no_post_tool_baseline": metrics(fresh, [False] * len(fresh)),
        "second_split_regression": score_group(fresh, model),
        # requested 单独展示，避免把四句需求混进主要分数。召回相关原帖和给出正确回答仍需另做检索评测。
        "requested": requested_scores(model),
        "scope": "人工构造的小规模同分布留出只估计是否搜帖的二分类能力。四句原始需求单列。此分数不衡量帖子的相关性、真实性或可见权限，不代表线上住户表现。模型拟合不使用帖子正文、住户身份或运营数据库，也不调用外部模型。",
    }
    # --check 比较解析后的模型和完整报告。任一不同都以非零状态退出，这个分支不会覆盖仓库里的文件。
    if args.check:
        if read(MODEL_PATH) != model or read(REPORT) != report:
            raise SystemExit("model/report differ from deterministic retraining")
    else:
        # 普通运行会更新两份 JSON。只想学习代码或验证复现性时建议使用上面的 --check 模式。
        save(MODEL_PATH, model)
        save(REPORT, report)
    # 终端只打印常用结果，按场景的统计、基线和数据摘要还要看完整报告。
    print(json.dumps({key: report[key] for key in ("training_rows", "threshold", "heldout_regression", "second_split_regression", "requested")}, ensure_ascii=False))


# 直接执行脚本时才进入 main，测试导入 fit、metrics 等函数不会自动训练或覆盖已有文件。
if __name__ == "__main__":
    main()
