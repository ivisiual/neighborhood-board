"""Read-only comparisons over explicit menu positions or previously displayed sales ranks."""
from dataclasses import dataclass
import re
from unicodedata import normalize

from dialogue import outcome
from planner import NUMBERS, Plan


@dataclass(frozen=True)
class Comparison:
    metric: str
    qty: int = 1
    ids: tuple = ()
    titles: tuple = ()
    best_only: bool = False


_NUMBER = r"(?:10|[一二两三四五六七八九十1-9])"
_POSITION = rf"第?({_NUMBER})(?:个|道菜?|项|款)?"
_TWO = re.compile(rf"^第({_NUMBER})(?:个|道菜?|项|款)?(?:和|跟|与|、){_POSITION}")
_FIRST = re.compile(rf"^前({_NUMBER})(?:个|道菜?|款)")
_AGAINST = re.compile(rf"(?:和|跟|与){_POSITION}比(?:起来|一下)?")
_EACH = re.compile(rf"(?:都|每[样道个种]|各自?|分别)(?:要|来|点)?({_NUMBER})份(?:一共|总共|合计|加起来)?(多少钱|多少元|多少块|价格)?")
_QUESTION = {
    "low": r"(?:哪[一]?[个道种款]菜?|哪个价钱|谁)(?:更|最|比较)?(?:便宜|划算|实惠)|最便宜的?(?:是?哪[个道种]菜?)?",
    "high": r"(?:哪一?[个道种款]菜?|谁)(?:更|最|比较)?贵|最贵的?(?:是?哪[个道种]菜?)?",
    "stock": r"(?:哪一?[个道种款]菜?)?(?:剩[的得]?|余量|库存|剩余份数)最多(?:的?是?哪[个道]菜?)?",
    "gap": r"(?:价格|单价|价钱)?(?:相?差|差价是?)多少(?:钱|元|块)?|比比价(?:格)?|比一下(?:价格)?",
    "price": r"(?:各自?|分别|都)(?:是|要|卖)?(?:多少钱|什么价|啥价|几块钱?)",
    "quantities": r"(?:各自?|分别|都)?(?:还有|还剩|剩|余量|库存)(?:多少|几)份",
    "total": r"(?:合计|总共|加起来|一共)(?:要)?多少钱",
}
_PAIR = re.compile(r"^(?:这|那)?(?:(?:两|2)(?:个|种|道菜?|款)|俩)")
_BY_PRICE = re.compile(rf"(?:那个|这个)?(便宜|贵)的(?:[那这]?[个份道]菜?)?"
                       rf"(?:(?:还剩|还有|剩)(?:多少|几)份?|(?:({_NUMBER})份)?(?:一共)?多少钱)")


def number(token):
    return NUMBERS[token] if token in NUMBERS else int(token)


def question_metric(question, *, followup=False):
    by_price = _BY_PRICE.fullmatch(question)
    if by_price:
        direction = "high" if by_price[1] == "贵" else "low"
        return direction + ("Price" if "钱" in question else "Stock"), number(by_price[2] or "1")
    portions = _EACH.fullmatch(question)
    if portions and (portions[2] or followup):
        return "total", number(portions[1])
    for metric, pattern in _QUESTION.items():
        if re.fullmatch(pattern, question):
            return metric, 1
    return None


def compare_displayed(text, memory):
    ids = memory.get("candidateIds")
    if not ids or "historyOffset" in memory:
        return None
    q = re.sub(r"\s+", "", normalize("NFKC", text)).rstrip("啊呢吗呀吧?!。")
    q = re.sub(r"^(?:请问|那(?!(?:两|俩|2))|帮我看看|刚才的?|这里面|里面|,)+", "", q)
    previous = memory.get("menuComparison", {})
    page = previous.get("ids", ids)
    if previous and len(ids) == 1 and len(page) >= 2:
        if re.fullmatch(r"另(?:外)?一[道个份]菜?", q):
            if len(page) != 2 or ids[0] not in page:
                return outcome("clarify", "还剩多道菜，请告诉我想比较第几道。", memory)
            other = 2 if ids[0] == page[0] else 1
            return {"plan": Plan(intent="offers"), "text": f"第{other}个" + previous["question"]}
        if q in ("便宜的", "贵的"):
            q += previous["question"]
    pair, first, against = _TWO.match(q), _FIRST.match(q), _AGAINST.fullmatch(q)
    reference = pair or first or _PAIR.match(q)
    if against and len(ids) == 1 and previous:
        chosen = [ids[0]]
        positions = [number(against[1])]
        metric, qty = "gap", 1
    else:
        rest = q[reference.end():].lstrip(",") if reference else q
        args = question_metric(rest, followup=bool(previous.get("each")) and text.rstrip("？?。").endswith("呢"))
        if reference and rest in ("多少钱", "价格", "什么价"):
            args = "price", 1
        if not args:
            return None
        metric, qty = args
        if not reference and metric in ("price", "total", "gap", "quantities") and len(ids) < 2:
            return None
        if not reference and (metric.startswith(("low", "high")) or metric == "stock") and len(ids) == 1 and len(page) > 1:
            ids = page
        chosen, positions = [], []
        if pair:
            positions = [number(n) for n in pair.groups()]
        elif first:
            positions = list(range(1, number(first[1]) + 1))
        elif reference and len(ids) != 2:
            return outcome("clarify", "想比较哪两道菜？可以说「第一个和第三个哪个便宜」。", memory)
        else:
            chosen = list(ids)
    for pos in positions:
        if pos > len(page) or page[pos - 1] in chosen:
            return outcome("clarify", "请从刚才的菜单中选不同的序号。", memory)
        chosen.append(page[pos - 1])
    if len(chosen) != 2 and metric == "gap":
        return outcome("clarify", "想比较哪两道菜的差价？", memory)
    return {"plan": Plan(intent="offers"),
            "compare": Comparison(metric, qty, ids=tuple(chosen), best_only=not reference and "最" in q)}


def _yuan(fen):
    return f"{fen // 100}.{fen % 100:02d}"


def compare_live(query, rows, memory):
    """Resolve every operand again. A missing row cannot be replaced by a new offer at that position."""
    if query.titles:
        groups = [[row for row in rows if row["title"].strip() == title] for title in query.titles]
        if any(len(group) > 1 for group in groups):
            return outcome("clarify", "同名餐食有多份报价，请先指定日期和午餐或晚餐，或打开菜单选具体餐食。", memory)
        missing = [name for name, group in zip(query.titles, groups) if not group]
        selected = [group[0] for group in groups if group]
    else:
        by_id = {row["offerId"]: row for row in rows}
        if any(key not in by_id for key in query.ids):
            return outcome("offers", "刚才选择的餐食已不全可订，请重新查看菜单后再比较。", memory, offers=[])
        selected = [by_id[key] for key in query.ids]
        missing = []
    page = [row["offerId"] for row in selected]
    # 两道并排比较后，新的序号指向刚展示的两张卡。单菜详情保留上次比较的顺序。
    metric, qty = query.metric, query.qty
    # 保持比较和预订两个动作分离。只有本轮真正展示的菜能成为下一次预订候选。
    if missing:
        text = "未找到可订的" + "、".join(missing) + "。"
        if selected:
            text += "目前可订：" + "、".join(
                f"{r['title']}剩 {r['remainingQty']} 份" if metric == "quantities" else
                f"{r['title']}（每份 {_yuan(r['unitPriceFen'])} 元）" for r in selected) + "。"
        if metric == "total":
            text += "无法按原组合计算总价。"
    elif metric == "quantities":
        text = "，".join(f"{r['title']}还剩 {r['remainingQty']} 份" for r in selected) + "。"
    elif metric == "stock":
        most = max(r["remainingQty"] for r in selected)
        selected = [r for r in selected if r["remainingQty"] == most]
        text = "刚才展示的菜里，" + "、".join(r["title"] for r in selected) + f"余量最多，剩余 {most} 份" + ("（每道）" if len(selected) > 1 else "") + "。"
    elif metric in ("price", "total", "available"):
        text = "、".join(f"{r['title']}每份 {_yuan(r['unitPriceFen'])} 元" for r in selected) + "。"
        if metric == "available":
            text = "现在都可订。" + text
        elif metric == "total":
            total = sum(r["unitPriceFen"] for r in selected) * qty
            text += f"各 {qty} 份合计 {_yuan(total)} 元。"
            if any(r["remainingQty"] < qty for r in selected):
                text += "有菜品余量不足，这只是按单价估算的金额。"
    else:
        amounts = [r["unitPriceFen"] for r in selected]
        high = metric.startswith("high")
        price = max(amounts) if high else min(amounts)
        best = [r for r in selected if r["unitPriceFen"] == price]
        names = "、".join(r["title"] for r in best)
        gap = max(amounts) - min(amounts)
        if metric.endswith("Price"):
            selected = best
            text = f"{names}每份 {_yuan(price)} 元。"
            if qty > 1:
                text += f"{qty} 份合计 {_yuan(price * qty)} 元。" if len(best) == 1 else f"每道菜 {qty} 份各 {_yuan(price * qty)} 元。"
                if any(row["remainingQty"] < qty for row in best):
                    text += "有菜品余量不足。"
        elif metric.endswith("Stock"):
            selected = best
            text = "，".join(f"{r['title']}还剩 {r['remainingQty']} 份" for r in best) + "。"
        elif not gap:
            text = f"{names}每份都是 {_yuan(price)} 元。" if len(best) > 1 else f"{names}每份 {_yuan(price)} 元。"
        elif len(selected) == 2:
            other = next(r["title"] for r in selected if r["unitPriceFen"] != price)
            text = f"{names}每份 {_yuan(price)} 元，比{other}{'贵' if high else '便宜'} {_yuan(gap)} 元。"
        else:
            text = f"刚才展示的菜里，{names}最{'贵' if high else '便宜'}，每份 {_yuan(price)} 元。"
        if metric in ("low", "high") and (query.best_only or len(selected) > 2):
            selected = best
    memory["menuTitles"] = [r["title"] for r in selected]
    memory["candidateIds"] = [r["offerId"] for r in selected]
    if selected:
        stock = metric == "quantities" or metric.lower().endswith("stock")
        price_request = f"{qty}份多少钱" if qty > 1 else "多少钱"
        comparison = {"ids": page, "question": "还剩几份" if stock else price_request}
        if metric == "total" and not missing:
            comparison["each"] = True
        if len(selected) == 1:
            comparison["unitPriceFen"] = selected[0]["unitPriceFen"]
        memory["menuComparison"] = comparison
    return outcome("offers", text, memory, offers=selected)
