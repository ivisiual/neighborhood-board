"""Meal booking workflow. Enabled only when a profile declares it."""

# 跟读路线：先从末尾的 meal_intercept 看“想看看”和“帮我订”怎样分流，再跟到
# offers_turn（看菜单）或 book_turn（生成报价）。agentflow.py 负责把这些函数接入图。
# 一条可逐步调试的对话在 tests/test_flow.py 的 test_select_and_complete_draft_across_turns。
import re
from dataclasses import asdict
from datetime import datetime, timedelta, timezone

from capabilities import SKILL_ANCHORS, register_interceptor
from dialogue import NON_MENU_SUBJECT, POLICY_OBJECT, REQUEST_BREAK, external_reply, outcome, preserved, reply
from preferences import personalize
from order_scope import current_orders
from menu_compare import compare_live
from menu_filters import MenuFilters, parse_menu_update
from menu_scope import (
    DAY_TOKEN, MORE, PERIOD_LABELS, apply_scope, extra_period, has_menu_context, local_today, menu_candidates, menu_detail,
    menu_scope_followup, service_date,
)
from planner import BOOKING, MENU_ORDINAL, NUMBERS, QUANTITY, QUANTITY_NUMBER, Plan, authoritative_intent, meal_slot, quantity


GENERIC_PIECES = {"米饭", "套餐", "一份", "这个", "午餐", "晚餐", "晚饭", "午饭", "餐食", "菜单", "什么", "怎么"}
PRICE = re.compile(r"多少钱|什么价|啥价|几块|卖多少|价格|价钱|单价")
STOCK = re.compile(r"还(?:有|剩)|剩多少份|几份|余量|库存|售罄|卖光")
COMPARE_ITEM = re.compile(r"(?:那|换成|再看看?)?(第[一二两三四五六七八九十0-9]+[个道项种款])(?:呢|怎么样|啥价|多少钱|还剩几份)?[？?。!！]*")
RELATIVE_PRICE = re.compile(r"(?:那|还有|有没有|有|能不能|再|换个|看看)*(?:比(?:这个|它|这道)更?|更|再)?"
                            r"(便宜|贵)(?:一?点|些)?的?(?:菜|餐食)?[呢吗么吧？?。!！]*")
FOLLOWUP = re.compile(
    r"(?:我要|就要|来|选|改成|要|那就|订)?"
    r"[零一二两三四五六七八九十0-9午晚餐饭上中今天明日年月号份碗.、，,和共 \-]+[吧呀。！!]?"
)
ABANDON = re.compile(
    r"不是(?:要|想|让你|叫你)(?:帮我)?(?:预[订定]|下单|订饭|订餐)|"
    r"(?:先不|不要|不用|不想|(?<!分)(?<!特)别)(?:再|真的?|直接|自动)?(?:你)?(?:(?:帮|替|给)我)?(?:直接|自动)?(?:预[订定]|[订定](?!单)|下单|来(?=[零一二两三四五六七八九十0-9]))|"
    r"(?:这份|这个|那个)?先?不订了|(?:不要|不用|不想)这份|^算了[。！!]?$|^取消(?:预订)?[。！!]?$"
)
# 只接受完整的放弃指令。如“撤了吧，不订那两份了”，其中的份数指原选择。
# 不吞掉“怎么取消订单”“不订两份，改成一份”等查询和更正。
_OLD_MEAL = r"(?:这|那|刚才的?)?(?:[零一二两三四五六七八九十0-9]*份|个|次|草稿|预订)"
_STOP_MEAL = (
    rf"(?:我|帮我)?(?:暂时|先)?(?:{_OLD_MEAL}先?)?"
    rf"(?:撤(?:掉|回)?|取消|放弃|算了|不(?:预?[订定](?!单)|要|用|点|下单)|别订)"
    rf"(?:{_OLD_MEAL})?[了吧啦啊呀]*"
)
STOP_SELECTION = re.compile(rf"{_STOP_MEAL}(?:[，,。\s]+{_STOP_MEAL})?(?:[，,。\s]*谢谢)?[，,。！!\s]*")
REVISED_COUNT = re.compile(
    r"不(?:订|要|是)[零一二两三四五六七八九十0-9]+\s*份[，,\s]*"
    r"((?:改成|换成|改为|换为)[零一二两三四五六七八九十0-9]+\s*份)[吧呀。！!]*"
)
# 仅在上一轮明确提问后使用。独立的“1”没有默认单位，不能成为下单依据。
SHORT_NUMBER = re.compile(rf"({QUANTITY_NUMBER})[吧呀啊。！!\s]*")
PORTION_ANSWER = re.compile(
    r"(?:嗯|好|好的|那就|就|那)?[，,\s]*(?:给我|帮我|我要|改一下|改成|改为|换成|换为)?\s*"
    r"(?P<slot>晚饭|晚餐|晚上|午饭|午餐|中午)?[，,\s]*(?:来|要|订)?\s*"
    rf"(?P<count>{QUANTITY_NUMBER})\s*(?P<unit>[份碗个])?(?:就行|就好|即可)?[了吧呀啊]*"
    r"(?:[，,\s]*谢谢)?[。！!\s]*"
)
SLOT_ANSWER = re.compile(r"(?:那就|就|改成|改为|换成|换为)?(晚饭|晚餐|晚上|午饭|午餐|中午)[吧呀啊。！!\s]*")
STOCK_CHECK = re.compile(r"(?:还?有|还剩|还能订|能订|够)\s*[一二两三四五六七八九十0-9]+\s*[份碗个](?:吗|么|不|没)?[？?。]*")
SWITCH_DISH = re.compile(
    r"(?:请)?(?:帮我|给我)?(?:改成|换成|改为|换为)([\u3400-\u9fff]{1,30}(?:饭|面|汤|粥|饺|菜|粉|套餐|沙拉))\s*"
    rf"(?:({QUANTITY_NUMBER})\s*[份碗个])?[吧呀。！!\s]*"
)
# 有唯一在售卡片才能用“就它，来两份”指代。纯询价、否定、含别的菜名的句子不适用。
ORDER_DISPLAYED = re.compile(
    r"(?:那|就|我选|我要)?(?:这个|这道菜?|这份|它)?[，,\s]*"
    r"(?:帮我|给我|我想)?(?:来|要|点|预?[订定])(?:个)?\s*[一二两三四五六七八九十0-9]+\s*[份碗][吧呀。！!\s]*"
)
LIMIT_QUESTION = re.compile(
    r"(?:最多|最少|一次|一单|每单|每人|一顿|一餐|每餐).{0,8}(?:预?[订定]|下单|买).{0,5}(?:几|多少)份|"
    r"(?:预订|下单|订餐).{0,6}(?:份数限制|限购|上限|下限)"
)
BROWSE_ONLY = re.compile(r"(?:(?:只(?:是)?|就)(?:想|要)?(?:先)?(?:看|浏览)|先看(?:看|一下|一眼))")
BARE_BROWSE = re.compile(r"(?:我)?(?:(?:只(?:是)?|就)(?:想|要)?(?:先)?|先)看(?:看|一下|一眼)?[吧呀。！!？?\s]*")
# A separate ticket request can be explicitly declined while a meal is requested.
# Bind the negation to the noun next to the booking verb; a passing mention of tickets
# elsewhere in a weather/travel condition is not enough to discard the user's veto.
OTHER_BOOKING_OBJECT = r"(?:高铁票?|火车票?|车票|机票|飞机票|电影票|演出票|门票|票|航班|酒店|宾馆)"
OBJECT_BEFORE_STOP = re.compile(OTHER_BOOKING_OBJECT + r"(?:的票)?(?:我|你|请|先|就|也|还是|这次|暂时)*$")
OBJECT_AFTER_STOP = re.compile(r"^(?:这|那)?(?:[一二两三四五六七八九十0-9]+)?(?:趟|场|张|个|班|家)?(?:明天|今晚|今天|后天)?(?:的)?" + OTHER_BOOKING_OBJECT)
# Allowed surrounding words for a resident replying to a menu with a named selection.
# The actual title is matched literally against offers at execution, never stripped into keywords.
CHOICE_PARTS = re.compile(
    rf"(?:{QUANTITY.pattern}|{DAY_TOKEN.pattern}|晚餐|晚饭|晚上|午餐|午饭|中午|"
    r"我选(?:择)?|就选|选择|那就|我要|就要|帮我|给我|替我|我想|预[订定]|下单|[订定]|"
    r"改成|改为|换成|换为|这个|那个|这份|那份|请|选|来|要|的|吧|呀|[，,、。！!\s])+"
)
DISH_FILLER = re.compile(
    r"帮我|请|给我|我想|订|预|定|午餐|晚餐|午饭|晚饭|中午|晚上|今晚|明早|明天|今天|"
    r"改成|改为|换成|换为|来|要|选|就|那|这|个|些|吧|呀|啊|的|了|再|先|和|跟|吗|呢|"
    r"餐|份|[零一二两三四五六七八九十0-9]|[。！!？?，,、.~～\s]"
)
SLOT_NAME = {"lunch": "午餐", "dinner": "晚餐"}
ORDER_STATE = {"SUBMITTED": "已提交", "CANCELLED": "已取消", "COMPLETED": "已完成"}

ACCEPT_MENU = re.compile(
    r"(?:那就|那)?(?:好[的啊呀哇]?|可以|行啊?|要|嗯嗯?|麻烦了|(?:帮我)?(?:看看|查查|找找|搜搜|[看查找搜]一?下))"
    r"(?:[，,\s]*(?:帮我)?(?:看看|查查|找找|搜搜|[看查找搜]一?下))?[吧呀啊啦。！!~～\s]*"
)
DECLINE_MENU = re.compile(r"(?:那就|那)?(?:不(?:用|要|看|了)|算了|先不看)(?:了|啦|吧|谢谢|[，,。！!\s])*")
OTHER_SUBJECT = re.compile(r"取[餐饭]|交接|取消|退款|帖|拼单|拼团|团购|留言|售后|快递|卖过|发过|几点取|配送|怎么做|教程|做法")


# 例：“今晚有什么饭”之后的“明天早上呢”。pending 只代表上次尚待回答的建议，
# 例如要不要改看午餐。这里不能把住户说的早餐直接解释成午餐。
def menu_period_turn(text, memory, pending, ctx, *, can_search_posts):
    """Only an explicit switch or a reply to our last suggestion may choose an alternative."""
    if pending:
        if DECLINE_MENU.fullmatch(text):
            keep = {"draftId": memory["draftId"]} if memory.get("draftId") else {}
            return outcome("text", "好，先不查了。", keep)
        # “好”本身没有指定对象。只有上一轮留下 next 才能还原同意的是查帖还是看另一餐。
        if ACCEPT_MENU.fullmatch(text):
            if pending["next"] == "posts":
                if not can_search_posts:
                    return None
                label = PERIOD_LABELS[pending["period"]]
                # 交给帖子节点的是改写后的检索问题。过去七天的帖子只能说明有人发过什么。
                return {"plan": Plan(intent="posts"), "text": f"最近七天有人发过{label}帖子吗"}
            return {"plan": Plan(intent="offers"), "text": SLOT_NAME[pending["next"]]}
        if MENU_ORDINAL.fullmatch(text.strip(" ？?！!。")):
            return outcome("clarify", "这里还没有可选的菜。想看午餐还是晚餐？", memory)
    if (ABANDON.search(text) or NON_MENU_SUBJECT.search(text) or OTHER_SUBJECT.search(text)
            or external_reply(text)):
        return None
    period = extra_period(text, browsing=has_menu_context(memory), pending=pending and pending["period"])
    if not period:
        return None
    # Changing to an unavailable period ends any partial selection. Only retain
    # the day, the resident's filters and an independently issued confirmation card.
    # 新日期优先。重新拼一个 keep，避免把昨晚选好的菜和数量带到明早。
    previous_day = memory.get("menuScope", {}).get("date") or memory.get("date")
    day = service_date(text, ctx) or previous_day
    keep = {"draftId": memory["draftId"]} if memory.get("draftId") else {}
    if day == "invalid":
        return outcome("clarify", "想看哪一天的菜单？请告诉我一个有效的日期。", keep)
    keep["menuScope"] = {"date": day} if day else {}
    # 用户没提新预算时，尽量保留之前的筛选条件。** 将普通字典按参数名传给构造函数。
    filters = parse_menu_update(text).apply(MenuFilters(**memory.get("menuFilters", {})))
    if filters.active:
        keep["menuFilters"] = asdict(filters)
    when = day_label(day, local_today(ctx)) + "的" if day else ""
    if period == "afternoon":
        return outcome("clarify", f"下午想看哪一餐？我可以查{when}午餐或晚餐。", keep)
    label = PERIOD_LABELS[period]
    # A second request for the same meal is a reason to offer a different source.
    # Never silently turn today's menu query into a historical listing search.
    # 只有重复问同一日期、同一餐段，且可查帖又没有菜单筛选条件时，才提出查帖建议。
    if (pending and period == pending["period"] and day == previous_day
            and can_search_posts and not filters.active):
        keep["menuPeriod"] = {"period": period, "next": "posts"}
        return outcome("text", f"你想找的是{when}{label}。预订菜单只列午餐和晚餐，"
                       f"要我找找最近一周邻居发的{label}帖子吗？", keep)
    alternative = "dinner" if period in ("late", "tea") else "lunch"
    # 在 memory 里存“下次回答好要做什么”。这一轮仍然只返回文字。
    keep["menuPeriod"] = {"period": period, "next": alternative}
    condition = f"按「{filters.describe()}」" if filters.active else ""
    return outcome("text", f"我这边只能查午餐和晚餐，查不到{when}{label}。"
                   f"要{condition}看看{when}{SLOT_NAME[alternative]}吗？", keep)


def visible_offers(rows, slot, day):
    now = datetime.now(timezone.utc)
    return [row for row in rows if row["remainingQty"] > 0
            and (not row.get("cutoffAt") or datetime.fromisoformat(row["cutoffAt"]) > now)
            and (not slot or slot in row["slots"]) and (not day or day == row["serviceDate"])]


# 先找完整菜名，再放宽到菜名片段。可能有多个同名或相似结果，交给调用方消歧。
def matching_offers(text, rows):
    exact = [row for row in rows if row["title"] in text or text.strip() == row["offerId"]]
    if exact:
        return exact
    found = []
    for row in rows:
        title = row["title"]
        for size in range(len(title), 1, -1):
            piece = next((title[i:i + size] for i in range(len(title) - size + 1)
                          if title[i:i + size] in text and title[i:i + size] not in GENERIC_PIECES), None)
            if piece:
                found.append(row)
                break
    return found


def foreign_dish(text, rows):
    if matching_offers(text, rows):
        return False
    return len(DISH_FILLER.sub("", DAY_TOKEN.sub("", text))) >= 2


DECLINE_DISH = re.compile(r"(?:我)?(?:先)?不(?:想)?(?:要|吃|选|点)(?:了)?[。！!]*")
CASUAL_CHOICE = re.compile(r"(?:那)?(?:我)?(?:就要|就选|想吃|来[个碗份])[吧呀啊。！!]*")


def displayed_booking(text, memory):
    """Match a complete, literal card title with only selection words around it."""
    ids, titles = memory.get("candidateIds", ()), memory.get("menuTitles", ())
    # 追问份数时列表已经收起，仍可点名放弃。通用的“取消预订”继续交给原有的草稿处理逻辑。
    pending = memory.get("offerTitle")
    if pending and not STOP_SELECTION.fullmatch(text) and DECLINE_DISH.fullmatch(text.replace(pending, "", 1).strip()):
        return outcome("text", "好的，先不选这道菜。")
    if not ids or len(ids) != len(titles) or "historyOffset" in memory:
        return None
    # 先取最长的完整菜名，防止“鸡蛋面”抢走“丝瓜鸡蛋面”。菜名里的“一份”也不代表用户选了份数。
    for title in sorted(set(titles), key=len, reverse=True):
        if not title or title not in text:
            continue
        rest = text.replace(title, "", 1).strip()
        if DECLINE_DISH.fullmatch(rest):
            return outcome("text", "好的，先不选这道菜。")
        # 白名单校验整句剩余部分。“我想问”“我在考虑”“多少钱”都不属于选择用语。
        if rest and not (CHOICE_PARTS.fullmatch(rest) or CASUAL_CHOICE.fullmatch(rest)):
            continue
        if len(QUANTITY.findall(rest)) > 1:
            return None
        return {"plan": Plan(intent="book"), "chosen_title": title, "text": text}
    return None


# 这里检查句子长得像不像一次选菜。能否对应到真实供餐记录，稍后还要查工具。
def named_menu_reply(text, memory):
    """A quantity and meal slot (or explicit choice) can answer the last menu prompt."""
    # 首句「我要晚餐一份…」没有“订”字。仅接受明确的第一人称选择，后续仍须完整匹配实时菜名。
    direct = (text.startswith("我要") and meal_slot(text) and len(QUANTITY.findall(text)) == 1
              and not OTHER_SUBJECT.search(text) and not ABANDON.search(text)
              and not re.search(r"查|看|问|规则|如果|假如|考虑|能不能|行不行|发[帖布]|订单", text))
    explicit = BOOKING.search(text) or direct
    if not (memory.get("candidateIds") or explicit) or quantity(text) is None:
        return False
    if not (meal_slot(text) or explicit or re.search(r"我选|就选|选择|我要|就要", text)):
        return False
    # Ordinals and information requests use their own routes.
    if (PRICE.search(text) or STOCK.search(text) or
            re.search(r"第.{1,4}[个份项种道款]|只想|看看|请问|多少|能否|是否|可以|吗|么|呢|[？?]", text)):
        return False
    return bool(CHOICE_PARTS.sub("", text))


# rows 来自这次重新读取的菜单，memory 记录用户当时看到了哪些选项。
# 返回列表而非一个值，调用方可以区分没找到、唯一命中和需要继续问三种情况。
def selected_offer(text, rows, memory):
    ids = memory.get("candidateIds", [])
    titles = memory.get("menuTitles", [])
    if len(ids) == len(titles) == 1 and ORDER_DISPLAYED.fullmatch(text):
        return [row for row in rows if row["offerId"] == ids[0] and row["title"] == titles[0]]
    if memory.get("booking") and (change := SWITCH_DISH.fullmatch(text)):
        return [row for row in rows if row["title"] == change[1]]
    if named_menu_reply(text, memory):
        # A live row must be one that was actually shown. Similar titles or replacement
        # offers cannot silently take the place of the resident's selection.
        displayed = memory.get("candidateIds")
        return [row for row in rows if (not displayed or row["offerId"] in displayed)
                and row["title"] in text
                and CHOICE_PARTS.fullmatch(text.replace(row["title"], "", 1))]
    if text.count("第") > 1:
        return []
    match = MENU_ORDINAL.search(text)
    if match:
        token = match[1]
        # 中文“一”和数字“1”都指第一个选项。用户从 1 数，Python 列表从 0 数。
        index = NUMBERS.get(token, int(token) if token.isdecimal() and len(token) <= 3 else 0)
        if 0 < index <= len(ids):
            # 用上一页的序号找到稳定 ID，再去新菜单按 ID 查。即便 A 售罄，也不能把 B 当成原来的第一项。
            return [row for row in rows if row["offerId"] == ids[index - 1]]
        return []
    named = matching_offers(text, rows)
    if named:
        return named
    # “晚餐”只补充餐次。如果明确说了一个当前菜单里没有的菜名，不能偷偷沿用旧菜。
    if memory.get("offerId") and not foreign_dish(text, rows):
        continuing = quantity(text) is not None or meal_slot(text) or re.search(r"改成|改为|换成|换为", text)
        if continuing or FOLLOWUP.fullmatch(text.strip()):
            kept = [row for row in rows if row["offerId"] == memory["offerId"]]
            if kept:
                return kept
    return []


# 数据层统一用分，例如 1800。仅在输出给住户时转成带两位小数的 18.00。
def yuan(amount):
    return f"{amount / 100:.2f}"


def slot_label(row):
    return "、".join(SLOT_NAME.get(slot, slot) for slot in row["slots"])


def compare_menu(text, memory):
    if memory.get("relativePrice") and RELATIVE_PRICE.fullmatch(text):
        return {"plan": Plan(intent="offers")}
    comparison = memory.get("menuComparison")
    if not comparison:
        return None
    if RELATIVE_PRICE.fullmatch(text) and "unitPriceFen" in comparison:
        return {"plan": Plan(intent="offers")}
    corrected = re.sub(r"^(?:不是|不对|说错了|我说错了)[，,\s]*(?:我(?:想)?问的是|我说的是|我是说|是)?", "", text)
    item = COMPARE_ITEM.fullmatch(corrected)
    if item and text != corrected and (PRICE.search(text) or STOCK.search(text)):
        return {"plan": Plan(intent="offers"), "text": corrected}
    if item and not PRICE.search(text) and not STOCK.search(text):
        return {"plan": Plan(intent="offers"), "text": item[1] + comparison["question"]}
    return None


# 询价、问库存和普通浏览共用一次菜单读取。返回的第二项决定本轮展示哪些卡片。
def describe_offers(text, rows, memory):
    named = matching_offers(text, rows)
    if not named and memory.get("offerId") and re.search(r"这份|这个|这道", text):
        named = [row for row in rows if row["offerId"] == memory["offerId"]]
    if PRICE.search(text) and not parse_menu_update(text).clear_price:
        qty = quantity(text)
        # All calculations use the live unit price in integer fen. This is a read-only estimate.
        def price(row):
            amount = row["unitPriceFen"]
            unit = f"{yuan(amount)} 元"
            if qty and qty > 0 and "单价" not in text:
                return f"{unit}，{qty} 份合计 {yuan(amount * qty)} 元"
            return unit

        target = named or rows
        if len(target) == 1:
            row = target[0]
            return f"{row['title']}单价 {price(row)}。", target
        if len({row["title"] for row in target}) == 1 and len({row["unitPriceFen"] for row in target}) > 1:
            parts = [f"{slot_label(row)} {price(row)}" for row in target]
            return f"{target[0]['title']}有不同价格：" + "，".join(parts) + "。你问的是哪一餐？", target
        parts = [f"{row['title']} {price(row)}" for row in target]
        return "当前单价：" + "，".join(parts) + "。", target
    if STOCK.search(text):
        target = named or rows
        if len(target) == 1:
            row = target[0]
            return f"{row['title']}还剩 {row['remainingQty']} 份。", target
        parts = [f"{row['title']}还剩 {row['remainingQty']} 份" for row in target]
        return "，".join(parts) + "。", target
    return menu_overview(rows), rows


def menu_overview(rows):
    names = "、".join(dict.fromkeys(row["title"] for row in rows))
    return f"这些餐食当前可订：{names}。可以告诉我菜名、餐别和份数。"


# 先看这餐有没有货，再区分饮食条件和价格条件。只有存在可比较的菜，最低价才有意义。
def empty_menu_reason(filters, available, period, has_scope):
    next_menu = "要看看其他餐次吗？" if has_scope else "等菜单更新后可以再来看看。"
    if not available:
        return f"{period}暂时没有可订的餐食。{next_menu}"

    # Only compare prices after checking the requested diet against this meal's
    # actual stock. Raising the budget cannot turn a meat dish into a vegetarian one.
    diet = MenuFilters(diet=filters.diet)
    eligible = [row for row in available if diet.matches(row)]
    diet_label = "纯素菜" if filters.diet == "vegan" else "素菜"
    if not eligible:
        return f"{period}有菜可订，但看菜名还无法确认哪道是{diet_label}。{next_menu}"
    lowest = min(row["unitPriceFen"] for row in eligible)
    subject = f"按菜名找到的{diet_label}" if filters.diet else "可订的菜"
    if filters.max_fen is not None and lowest > filters.max_fen:
        return (f"{period}{subject}最低每份 {yuan(lowest)} 元，超过了你定的 {yuan(filters.max_fen)} 元。"
                "想换个预算看看吗？")
    prices = MenuFilters(min_fen=filters.min_fen, max_fen=filters.max_fen).describe()
    return f"{period}{subject}里，没有每份价格{prices}的。想换个价格范围看看吗？"


def day_label(day, today):
    labels = {(today + timedelta(days=offset)).isoformat(): name
              for offset, name in enumerate(("前天", "昨天", "今天", "明天", "后天"), -2)}
    return labels.get(day, day)


def describe_recommendations(filters, rows, scope, today, available):
    def when(day, slot):
        return day_label(day, today) + slot

    if not rows:
        period = when(scope.get("date", ""), SLOT_NAME.get(scope.get("slot"), "")) or "目前"
        return empty_menu_reason(filters, available, period, bool(scope))
    prefix = "按菜名看，" if filters.diet else ""
    if len(rows) == 1:
        row = rows[0]
        budget = "，在你的预算内" if filters.min_fen is not None or filters.max_fen is not None else ""
        message = (f"{prefix}{when(row['serviceDate'], slot_label(row))}可以选{row['title']}，"
                   f"每份 {yuan(row['unitPriceFen'])} 元{budget}。")
    else:
        items = [f"{i}. {row['title']} · {when(row['serviceDate'], slot_label(row))} · {yuan(row['unitPriceFen'])} 元/份"
                 for i, row in enumerate(rows, 1)]
        message = f"{prefix}有这几道可以选。\n" + "\n".join(items)
    if filters.diet == "vegan":
        message += "严格纯素的话，建议再向供餐人确认配料和用油。"
    return message


def menu_exhausted(scope, previous, *, history=False):
    period = " ".join(part for part in (scope.get("date"), SLOT_NAME.get(scope.get("slot"))) if part)
    subject = "供餐记录" if history else "可订餐食"
    condition = "符合条件的" if previous.get("menuFilters") else ""
    message = f"{period}{condition}{subject}已经看完了。"
    if scope.get("slot") == "dinner":
        message += "想换换口味，可以问我“明天午餐有什么菜”。"
    else:
        message += "想换个餐次或调整预算吗？"
    return outcome("text", message, previous) if history else outcome("offers", message, previous, offers=[])


# 回看菜单返回纯文字。即使看起来也有菜名、单价和序号，也不能把这页变成待订的候选。
def history_turn(scope, filters, records, previous, *, today=False, more=False, detail=""):
    # History can be browsed, never reused as the input to a quote.
    memory = {"menuScope": scope}
    if previous.get("draftId"):
        memory["draftId"] = previous["draftId"]
    if filters.active:
        memory["menuFilters"] = asdict(filters)
    slot = scope.get("slot")
    rows = [row for row in records if (not slot or slot in row["slots"]) and filters.matches(row)]
    rows.sort(key=lambda row: "lunch" not in row["slots"])
    # historyOffset 是本页第一项在过滤后列表中的位置。查详情停在本页，翻页才加 10。
    start = previous.get("historyOffset", 0) if more or detail else 0
    if more:
        start += 10
    shown = rows[start:start + 10]
    memory["historyOffset"] = start
    day = scope["date"]
    if not shown:
        if more:
            return menu_exhausted(scope, previous, history=True)
        period = day + " " + SLOT_NAME.get(slot, "")
        condition = "符合条件的" if filters.active else ""
        return outcome("text", f"{period}没有查到{condition}供餐记录。要换一天看看吗？", memory)
    # 菜名用于理解“刚才的那道菜”。这里没有填 candidateIds，防止把历史记录当在售记录。
    memory["menuTitles"] = [row["title"] for row in shown]
    if detail:
        match = MENU_ORDINAL.search(detail)
        if match:
            token = match[1]
            index = NUMBERS.get(token, int(token) if token.isdecimal() and len(token) <= 3 else 0)
            if not 1 <= index <= len(shown):
                return outcome("text", "这一页没有这道菜。", memory)
            shown = [shown[index - 1]]
        else:
            shown = [row for row in shown if row["title"] in detail] or shown
    if slot:
        period = SLOT_NAME[slot]
        lines = [f"今天的{period}已截单或售罄，不能预订。" if today
                 else f"{day} 的{period}已结束，不能预订。"]
        lines.extend(f"{i}. {row['title']} · {yuan(row['unitPriceFen'])} 元/份"
                     for i, row in enumerate(shown, 1))
    else:
        lines = [f"{day} 的菜单"]
        lines.extend(f"{slot_label(row)} · {row['title']} · {yuan(row['unitPriceFen'])} 元/份" for row in shown)
        lines.append("这些餐食已截单或售罄，不能预订。" if today else "当天供餐已结束，不能预订。")
    if start + 10 < len(rows):
        lines.append("回复“下一页”查看更多。")
    return outcome("text", "\n".join(lines), memory)


# 调试“20 块以内有啥好吃的 → 不要肉，换成晚餐呢”，分别观察两轮的
# previous、update、scope、filters 和最终 shown。前两项是旧状态和本轮变化。
def offers_turn(state, profile):
    text = state["text"]
    previous = state["memory"]
    ranked_title = state.get("ranked_title")
    compare = state.get("compare")
    title = ranked_title or state.get("menu_title")
    # 从榜单等入口点名重新查菜，原来的翻页位置和候选列表不再适用。
    if title or (compare and compare.titles):
        previous = {k: v for k, v in previous.items() if k == "draftId"}
    memory = preserved(previous, profile)
    update = parse_menu_update(text)
    old_filters = MenuFilters(**previous.get("menuFilters", {}))
    comparison = previous.get("menuComparison", {})
    baseline = previous.get("relativePrice")
    if not baseline and "unitPriceFen" in comparison:
        baseline = {"price": comparison["unitPriceFen"], "low": old_filters.min_fen, "high": old_filters.max_fen}
    relative = not compare and baseline and RELATIVE_PRICE.fullmatch(text)
    more = bool(MORE.fullmatch(text) and ("candidateIds" in previous or "historyOffset" in previous
                                          or previous.get("menuScope") or previous.get("menuFilters")))
    referenced_detail = "candidateIds" in previous and menu_detail(text, previous)
    detail = referenced_detail or (old_filters.active and not update.active and (
        PRICE.search(text) or re.search(r"还剩|几份|余量|库存|售罄|卖光", text)
    ))
    # 只有追问才沿用旧范围。scope 管日期和午晚餐，filters 管预算和饮食条件。
    continuing = (compare or update.active or more or detail or relative or menu_scope_followup(text)
                  or ("historyOffset" in previous and menu_detail(text, previous)))
    scope = apply_scope(text, previous.get("menuScope", {}) if continuing else {}, state["context"])
    if reference := state.get("rank_reference"):
        scope = reference["liveScope"]
        memory["rankedMenu"] = reference
        text = reference["detail"]
    if scope is None:
        return outcome("clarify", "想看哪一天、哪一餐？请告诉我一个有效的供餐日期和餐次。", previous)
    # update.apply 只替换本轮明确指定的部分。全新问题则从空条件起步。
    filters = update.apply(old_filters) if continuing else MenuFilters()
    if relative:
        # 连续比较以原单价为准，切换方向时恢复比较之前的预算，避免把临时上限当成用户预算。
        price, low, high = baseline["price"], baseline["low"], baseline["high"]
        if relative[1] == "便宜":
            high = min(high, price - 1) if high is not None else price - 1
        else:
            low = max(low or 0, price + 1)
        if high is not None and high < (low or 0):
            return outcome("offers", "这个预算里没法再比较了。想换个预算或餐次吗？", previous, offers=[])
        filters = MenuFilters(low, high, filters.diet)
    if (filters.active or old_filters.active) and not (detail and previous.get("booking")):
        # A new shortlist supersedes any unfinished choice; an existing quote
        # remains independently confirmable from its original card.
        memory = {"draftId": previous["draftId"]} if previous.get("draftId") else {}
    if relative:
        memory["relativePrice"] = baseline
    if scope:
        memory["menuScope"] = scope
    ctx = state["context"]
    day = scope.get("date")
    today = local_today(ctx).isoformat()
    history_detail = text if "historyOffset" in previous and menu_detail(text, previous) else ""
    # 昨天直接读供餐记录。今天刚看完历史页又说“下一页”时，也应继续翻历史。
    if day and (day < today or (day == today and "historyOffset" in previous and (more or history_detail))):
        return history_turn(scope, filters, ctx.menu_history(day), previous,
                            more=more, today=day == today, detail=history_detail)
    # 平时先查可订项。仅当指定今天且对应餐次没有可订项等条件成立时，才考虑补查当天记录。
    rows = visible_offers(ctx.offers(day=day, slot=scope.get("slot")), scope.get("slot"), day)
    if day == today and not rows and not title and not detail and not compare:
        records = ctx.menu_history(day)
        if any(not scope.get("slot") or scope["slot"] in row["slots"] for row in records):
            return history_turn(scope, filters, records, previous, today=True, more=more)
    if "historyOffset" in previous:
        more = False
    if title:
        if ranked_title:
            rows = [row for row in rows if row["title"].strip() == ranked_title]
        else:
            rows = [row for row in rows if title.casefold() in row["title"].casefold()]
        if not rows:
            return outcome("offers", f"小区当前可订的菜单里没找到“{title}”。", memory, offers=[])
    available = rows
    # 先按用户这次提出的硬条件筛选。例如一份 1750 分的炒饭不能出现在 15 元以内的列表里。
    if filters.active:
        memory["menuFilters"] = asdict(filters)
    # 暂停口味不影响预算。保留上轮的饮食条件供下一轮恢复，本轮刚提出的限制仍然生效。
    if update.pause_preferences and filters.diet and not update.values.diet:
        filters = MenuFilters(filters.min_fen, filters.max_fen)
    if filters.active:
        rows = sorted((row for row in available if filters.matches(row)), key=lambda row: row["serviceDate"])
    if compare:
        # 只比较之前展示的候选，不能按实时排序用别的菜顶替。
        for key in ("booking", "offerId", "qty", "slot", "date", "candidateIds"):
            memory.pop(key, None)
        return compare_live(compare, rows, memory)
    note = ""
    prefs = getattr(state["context"], "preferences", None)
    # 个人偏好是额外的一步。主动指定饮食条件、取消忌口或查看具体菜时，尊重当前操作。
    if update.pause_preferences:
        note = "这次先不按之前的口味筛选。若涉及过敏，请先向供餐人核实配料和做法。"
    elif prefs is not None and rows and not (detail or title or filters.diet or update.clear_diet):
        rows, note = personalize(rows, prefs.read())
        if not rows:
            return outcome("offers", note + "这次没有合适的菜。可以说“查看我的偏好”。", memory, offers=[])
    if detail:
        page = comparison.get("ids", previous.get("candidateIds", []))
        displayed = page if MENU_ORDINAL.search(text) else previous.get("candidateIds", ())
        # 详情问题只能在刚才展示的范围内找。商品消失时明确提示，不能临时换一个替代品。
        rows = [row for row in rows if row["offerId"] in displayed]
        if MENU_ORDINAL.search(text) or any(title in text for title in previous.get("menuTitles", ())):
            rows = selected_offer(text, rows, {**previous, "candidateIds": displayed})
        if not rows:
            return outcome("offers", "刚才的列表里找不到对应的可订菜品了，要再看看菜单吗？",
                           previous, offers=[])
    if more:
        # Keep stable IDs across pages even when an offer sells out or the live order changes.
        # 并集运算符 | 把更早页的 ID 与上一页的 ID 合并。跳过已看项可以应对实时排序变化。
        seen = set(previous.get("menuSeen", ())) | set(previous.get("candidateIds", ()))
        rows = [row for row in rows if row["offerId"] not in seen]
        if not rows:
            return menu_exhausted(scope, previous)
        memory["menuSeen"] = sorted(seen)
    if filters.active and not detail:
        shown = rows[:10]
        memory.update(menu_candidates(shown))
        message = describe_recommendations(filters, shown, scope, local_today(state["context"]), available)
        if relative:
            reference = yuan(baseline["price"])
            message = (f"比每份 {reference} 元更{relative[1]}的有这些。\n{message}" if shown else
                       f"同样条件下，没找到比每份 {reference} 元更{relative[1]}的菜。要换个预算吗？")
        elif not shown and old_filters.active and (filters.min_fen, filters.max_fen) != (old_filters.min_fen, old_filters.max_fen):
            price = MenuFilters(min_fen=filters.min_fen, max_fen=filters.max_fen).describe()
            if price:
                message = f"按每份{price}重新看过了。{message}"
        return outcome("offers", note + message, memory, offers=shown)
    rows = rows[:10]
    if not rows:
        message = f"{scope['date']} 没有符合条件的可订餐食。" if scope.get("date") else "当前条件下没有可订餐食。"
        return outcome("offers", message, memory, offers=[])
    if detail:
        # An item inquiry does not make the other cards on the previous page unseen.
        memory["menuSeen"] = sorted(set(previous.get("menuSeen", ())) | set(previous.get("candidateIds", ())))
    message, shown = describe_offers(text, rows, previous)
    shown = shown[:10]
    if detail or ranked_title:
        # 原列表顺序用于只读比较。可以预订的候选仍限定为这一轮展示的卡片。
        portions = quantity(text) if PRICE.search(text) and "单价" not in text else None
        question = f"{portions}份多少钱" if portions else "多少钱"
        memory["menuComparison"] = {"ids": page if detail else [row["offerId"] for row in shown],
                                    "question": question if PRICE.search(text) else "还剩几份"}
        if len(shown) == 1:
            memory["menuComparison"]["unitPriceFen"] = shown[0]["unitPriceFen"]
    memory.update(menu_candidates(shown))
    return outcome("offers", note + message, memory, offers=shown)


# 查单是独立的读操作。订单状态来自工具，不能从曾经生成过报价推测出已成交。
def orders_turn(state, profile):
    scope = state.get("order_scope", {})
    rows = current_orders(state["context"].my_orders(), scope)
    if len(rows) == 1 and rows[0].get("status") in ORDER_STATE:
        text = f"查到 1 笔订单，状态是{ORDER_STATE[rows[0]['status']]}。"
    elif rows:
        text = "以下是你的订单。"
    else:
        text = "当前没有查到你的订单。"
    labels = []
    if scope.get("date"):
        labels.append(scope["date"] + " 下单")
    if scope.get("status"):
        labels.append(ORDER_STATE[scope["status"]])
    price = MenuFilters(scope.get("min"), scope.get("max")).describe()
    if price:
        labels.append("整单" + price)
    if labels:
        text = " · ".join(labels) + "\n" + text
    return outcome("orders", text, {**preserved(state["memory"], profile), "orderScope": scope}, orders=rows)


# 这是输入框里打出“确认”的路径。这里只有文字引导，真正提交请跟小程序的确认按钮。
def confirm_turn(state, profile):
    memory = preserved(state["memory"], profile)
    if memory.get("draftId"):
        return outcome(
            "text",
            "请在小程序确认卡上核对金额并点击「确认提交订单」。你也可以到「我的订单」查询结果。",
            memory,
        )
    if memory.get("offerId") or memory.get("booking"):
        return outcome("text", "还没有生成待确认的草稿。补全餐别和份数后，我再请你核对报价。", memory)
    return outcome("text", "还没有待确认的预订。想订什么餐？", memory)


def booking_answer(text, memory, prompt):
    """Use only the last question to fill a missing unit, then recheck the live offer in book_turn."""
    if not memory.get("booking"):
        return None
    short = SHORT_NUMBER.fullmatch(text)
    if prompt == "choice" and short and memory.get("candidateIds"):
        number = quantity(short[1] + "份")
        if not 1 <= number <= len(memory["candidateIds"]):
            return outcome("clarify", "请选择刚才菜单中的序号，例如「第一个」。",
                           {**memory, "bookingPrompt": prompt})
        return {"plan": Plan(intent="book"), "text": f"第{number}个"}
    offer = memory.get("offerId")
    after_detail = offer and memory.get("menuComparison") and memory.get("candidateIds") == [offer]
    if prompt not in ("qty", "slot") and not after_detail:
        return None
    # 插问价格或库存只查选中的菜。稍后可明确说“两份”，但不能把询价后的孤立数字当成下单。
    detail = "还剩几份" if STOCK_CHECK.fullmatch(text) else text
    if offer and not MENU_ORDINAL.search(detail) and menu_detail(detail, {}):
        scope = {k: memory[k] for k in ("date", "slot") if k in memory}
        return {"plan": Plan(intent="offers"), "text": detail,
                "memory": {**memory, "candidateIds": [offer], "menuScope": scope}}
    if prompt == "slot" and short:
        return outcome("clarify", "要订午餐还是晚餐？请直接回复餐次。",
                       {**memory, "bookingPrompt": prompt})
    if slot_answer := SLOT_ANSWER.fullmatch(text):
        return {"plan": Plan(intent="book"), "text": slot_answer[1]}
    if change := SWITCH_DISH.fullmatch(text):
        count = change[2] + "份" if change[2] else ""
        return {"plan": Plan(intent="book"), "text": f"换成{change[1]}{count}"}
    if count := PORTION_ANSWER.fullmatch(text):
        slot = count["slot"] or ""
        if after_detail and not count["unit"]:
            return None
        return {"plan": Plan(intent="book"), "text": f"{slot}{count['count']}份"}
    return None


def displayed_ids(memory, title, day, slot):
    """Narrow by the original cards before looking at today's inventory."""
    schedule = memory.get("menuSchedule", {})
    matches = []
    # 兼容升级前只存过编号和菜名的会话。缺失的日期、餐次由原查询范围和本轮在售数据提供。
    for key, name in zip(memory["candidateIds"], memory["menuTitles"]):
        card = schedule.get(key)
        if card and ((day and card["date"] != day) or (slot and slot not in card["slots"])):
            continue
        if name == title:
            matches.append(key)
    return matches


def same_card(row, memory):
    """Compare identities only on the booking path, never by position on a comparison page."""
    key = row["offerId"]
    if key == memory.get("offerId") and memory.get("offerTitle"):
        return row["title"] == memory["offerTitle"] and row["serviceDate"] == memory["date"]
    card = memory.get("menuSchedule", {}).get(key)
    if not card:
        return True
    titles = dict(zip(memory["candidateIds"], memory["menuTitles"]))
    return (row["title"] == titles.get(key) and row["serviceDate"] == card["date"]
            and set(row["slots"]) == set(card["slots"]))


def unavailable_choice():
    # 此时没有再次展示候选。清掉未完成选择，避免接下来的“1”误选另一道菜。
    return outcome("offers", "刚才选的餐食已变更或不可订，请重新查看菜单再选。", offers=[])


# 每次收到一句话都重新进函数，old 来自上一轮保存的 memory。
def book_turn(state, profile):
    del profile
    text, ctx = state["text"], state["context"]
    old = state["memory"]
    plan = state["plan"]
    title = state.get("chosen_title")
    if title:
        text = text.replace(title, "", 1)
    # Last line of defence when a mixed request or planner bypasses the menu prompt.
    if extra_period(text, browsing=True):
        return outcome("clarify", "目前只能预订午餐或晚餐。请选好餐次再告诉我菜名和份数。")
    # The model cannot invent an order quantity or slot. Require evidence from this turn or memory.
    # 从原话提取可核对的份数和餐次。plan 只是计划，模型给出的数量若和原文不一致就要追问。
    explicit_qty, explicit_slot = quantity(text), meal_slot(text)
    if plan.qty is not None and explicit_qty != plan.qty:
        return outcome("clarify", "请用「两份」或「2 份」这样的格式告诉我份数。", old)
    # 显式使用 is not None，连无效的 0 也必须进入后面的范围检查，不能退回旧份数。
    qty = explicit_qty if explicit_qty is not None else old.get("qty")
    scope = old.get("menuScope", {})
    slot = explicit_slot or old.get("slot") or scope.get("slot")
    day = service_date(text, ctx) or old.get("date") or scope.get("date")
    # 明确要求另一天、另一餐的完整预订可重新查菜。其余点名只认原卡片，不能用新上架的同名菜补位。
    new_day = (scope.get("date") and day != scope["date"] and "menuFilters" not in old
               and explicit_qty and explicit_slot and BOOKING.search(state["text"])
               and named_menu_reply(state["text"], {}) and not MENU_ORDINAL.search(state["text"]))
    chosen_ids = None
    if title and not new_day and day != "invalid":
        chosen_ids = displayed_ids(old, title, day, slot)
        if not chosen_ids:
            return unavailable_choice()
        # 全部菜单可能跨天。若已点名唯一的一张卡，就用它的日期和唯一餐次查询，避免宽泛查询漏掉它。
        if len(chosen_ids) == 1 and (card := old.get("menuSchedule", {}).get(chosen_ids[0])):
            day = card["date"]
            if len(card["slots"]) == 1:
                slot = card["slots"][0]
    # 回顾页可能列出了今天已经结束的晚餐。即使日期等于今天，这一页也只能看。
    if day and day != "invalid" and (day < local_today(ctx).isoformat()
                                    or ("historyOffset" in old and day == scope.get("date"))):
        if day == scope.get("date") and "historyOffset" in old:
            return outcome("text", f"{day} 的这份菜单仅供回顾，不能预订。要看看可订的菜单吗？", old)
        keep = {"menuScope": {"date": day}, "historyOffset": 0}
        if old.get("draftId"):
            keep["draftId"] = old["draftId"]
        return outcome("text", f"{day} 的这次供餐已结束，不能预订。要看看可订的菜单吗？", keep)
    # booking=True 说明正在收集信息。这里只保留已知值，后续能继续问缺少的项。
    memory = {"booking": True, **{k: v for k, v in (("qty", qty), ("slot", slot), ("date", day)) if v is not None}}
    if "menuFilters" in old:
        memory.update(menuFilters=old["menuFilters"], candidateIds=old.get("candidateIds", []), menuScope=scope)
    invalid_count = qty is not None and not 1 <= qty <= 5
    if invalid_count:
        memory.pop("qty", None)
        # 只有单纯补份数时才沿用旧菜。换菜又超限时，先查清新菜，再追问份数。
        if not title and (not old.get("booking") or PORTION_ANSWER.fullmatch(text)):
            memory.update({key: old[key] for key in ("offerId", "offerTitle") if key in old})
            return outcome("clarify", "每单可订 1 至 5 份，请重新选择整数份数。", {**memory, "bookingPrompt": "qty"})
        qty = None
    if day == "invalid":
        memory.pop("date", None)
        return outcome("clarify", "请提供有效的供餐日期。", memory)
    # 在真正生成报价前重新取可售数据。用户阅读菜单期间，库存、价格或供餐状态可能已经改变。
    rows = visible_offers(ctx.offers(day=day, slot=slot), slot, day)
    if "menuFilters" in old:
        # Recheck live price, diet and stock before drafting. A replacement offer
        # or one outside the last ten displayed cards cannot take an ordinal's place.
        filters = MenuFilters(**old["menuFilters"])
        live = {row["offerId"]: row for row in rows if filters.matches(row)}
        # 用旧 ID 的顺序从新字典取记录，同时要求现在仍符合筛选条件。
        rows = [live[key] for key in old.get("candidateIds", ()) if key in live]
        if not rows:
            memory.pop("booking")
            memory["candidateIds"] = []
            return outcome("offers", "上次列出的菜现在都不符合条件了，要调整预算或再看看菜单吗？",
                           memory, offers=[])
    if chosen_ids:
        live = {row["offerId"]: row for row in rows if row["title"] == title}
        selected = [live[key] for key in chosen_ids if key in live]
        # 同名的两张卡即使只剩一张，也不能推断住户本来就想选幸存的那张。
        if len(selected) != len(chosen_ids):
            return unavailable_choice()
    elif old.get("offerTitle") and (PORTION_ANSWER.fullmatch(text) or SLOT_ANSWER.fullmatch(text)):
        # 回答“1”只补数量。报价前再核对编号和菜名，日期、餐次及库存已经过 visible_offers 过滤。
        selected = [row for row in rows if row["offerId"] == old["offerId"]]
        if not selected:
            return unavailable_choice()
    else:
        selected = selected_offer(state["text"], rows, {} if new_day else old)
    # 点名、选序号、补时间或份数都会走到这里。查价使用的原页序号不能当作商品身份。
    if not new_day and any(not same_card(row, old) for row in selected):
        return unavailable_choice()
    # 首轮“帮我订两份”缺少菜名。保留 qty=2 和候选 ID，等用户说“第一个”。
    if len(selected) != 1:
        choices = (selected or rows)[:10]
        if not choices:
            return outcome("offers", "当前条件下没有可预订餐食，请返回餐食列表重新选择。", offers=[])
        memory.update(menu_candidates(choices))
        return outcome("clarify", "请选择要预订的菜品，例如回复「第一个」。",
                       {**memory, "bookingPrompt": "choice"}, offers=choices)
    offer = selected[0]
    # 确定唯一菜品后，日期取自供餐记录。接着看这道菜是否只有一个可选餐次。
    memory.update(offerId=offer["offerId"], offerTitle=offer["title"], date=offer["serviceDate"])
    if not slot and len(offer["slots"]) == 1:
        slot = offer["slots"][0]
    if slot:
        memory["slot"] = slot
    # 午餐和晚餐都能选时，先结束这一轮。下一轮说“晚餐”，会从函数顶部重算并补齐 slot。
    if not slot:
        return outcome("clarify", "你要订午餐还是晚餐？", {**memory, "bookingPrompt": "slot"})
    if qty is None:
        prompt = "每单可订 1 至 5 份。" if invalid_count else ""
        return outcome("clarify", f"{prompt}你想订几份{offer['title']}？直接回复 1 至 5 即可。",
                       {**memory, "bookingPrompt": "qty"})
    # 库存不足时单独移除份数，住户可以重新说数量，已明确的菜品仍可沿用。
    if qty > offer["remainingQty"]:
        memory.pop("qty", None)
        return outcome("clarify", f"当前还可订 {offer['remainingQty']} 份，请重新选择份数。",
                       {**memory, "bookingPrompt": "qty"})
    # 到这里才调用创建草稿工具。向工具传 ID、餐次、份数，金额和报价编号由工具返回。
    draft = ctx.create_draft(offer["offerId"], slot, qty)
    # draft 用于画确认卡，memory 只留 draftId。两者用途不同，下一句“确认”不会再次生成草稿。
    return outcome("draft", "请核对以下报价和取餐信息，线下结算。点击小程序确认卡才会提交订单。",
                   {"draftId": draft["draftId"]}, draft=draft)


# 混合问句有时会拆成可处理和超出能力的部分。丢掉的那部分若影响预订，不能贸然执行。
def guard_omitted_booking(omitted_parts):
    """Honor a meal-booking veto even when its condition was removed as out of scope."""
    for part in omitted_parts:
        for stop in ABANDON.finditer(part):
            if OBJECT_BEFORE_STOP.search(part[:stop.start()]) or OBJECT_AFTER_STOP.match(part[stop.end():]):
                continue
            return {"reply": reply("text", "好的，这次先不预订。"), "forget_booking": True}
    return None


# 这是 dialogue.local_turn 调的订餐拦截器。返回 None 表示交给后面的逻辑继续判断。
def meal_intercept(text, memory, profile):
    active = bool(memory.get("booking") or memory.get("offerId") or memory.get("candidateIds"))
    stop = ABANDON.search(text)
    # “最多能订几份”需要看规则。问句里出现“订”并不能证明用户此刻要下单。
    if "answer_policy" in profile.skills and not re.search(r"拼单|拼团|团购|闲置|二手", text):
        limit = LIMIT_QUESTION.search(text)
        if limit:
            # Retrieve by the actual question, dropping asides such as a negated booking.
            question = limit.group().replace("买", "订")
            return {"plan": Plan(intent="rule"), "text": question, "forget_booking": bool(stop)}
    browse_terms = QUANTITY.sub("", DAY_TOKEN.sub("", text)).strip(" ，,。！!？?、")
    bare_browse = BARE_BROWSE.fullmatch(browse_terms)
    if memory.get("draftId") and bare_browse and not active:
        return {"reply": reply("text", "好的，可以先看看已有的报价卡和取餐信息。")}
    browsing_meals = BROWSE_ONLY.search(text) and (
        SKILL_ANCHORS["search_offers"].search(text) or (active and bare_browse)
    ) and not re.search(r"我的订单|订单状态|规则|规定|流程|怎么取消", text)
    # “先别订，只想看看”转到只读菜单，清掉未完成选择，保留已经签发的卡片编号。
    if browsing_meals:
        # Drop any unfinished selection, but browsing a new menu does not cancel a previous quote.
        keep = {"draftId": memory["draftId"]} if memory.get("draftId") else {}
        return {"plan": Plan(intent="offers"), "memory": keep}
    # 放弃选择后，如果还有独立的查单或问规则请求，就只把那部分交给后续节点。
    if stop:
        # Only an independent, explicit read request may survive a negated booking.
        # Give the downstream tool just that question, not the negated dish and quantity.
        for part in REQUEST_BREAK.split(text[stop.end():])[1:]:
            question = re.sub(r"^(?:我)?(?:还)?(?:想问|想知道|请问)(?:一下)?", "", part.strip()).strip()
            if "get_my_orders" in profile.skills and authoritative_intent(question) == "orders":
                return {"plan": Plan(intent="orders"), "text": question, "forget_booking": True}
            if ("answer_policy" in profile.skills and POLICY_OBJECT.search(question)
                    and re.search(r"怎么|如何|规定|规则|流程|条件|须知", question)):
                return {"plan": Plan(intent="rule"), "text": question, "forget_booking": True}
        return {"reply": reply("text", "好的，这次预订先到这里。"), "forget_booking": True}
    if bare_browse:
        return {"reply": reply("clarify", "想看看今天的菜单，还是之前的订单？")}
    if (memory.get("menuFilters") and not memory.get("candidateIds")
            and MENU_ORDINAL.fullmatch(text.strip(" ？?！!。"))):
        return {"reply": reply("clarify", "刚才的条件下没有可选的菜。要换个预算或餐次再看看吗？")}
    if quantity(text) is not None and PRICE.search(text) and authoritative_intent(text, profile.lexicon) in ("book", "offers"):
        return {"plan": Plan(intent="offers")}
    if named_menu_reply(text, memory):
        if re.search(r"没(?:想好|决定)|还在考虑", text):
            return {"reply": reply("text", "好的，等你确定菜品和份数后再预订。"), "forget_booking": True}
        if len(QUANTITY.findall(text)) > 1 and not re.search(r"改成|改为|换成|换为", text):
            return {"reply": reply("clarify", "这道菜要订几份？请告诉我一个份数。")}
        return {"plan": Plan(intent="book")}
    # A new date after a read-only menu continues browsing, even if the meal slot is omitted.
    if memory.get("candidateIds") and not memory.get("booking") and DAY_TOKEN.search(text):
        rest = DAY_TOKEN.sub("", text).strip(" 那的呢呀吧？?。！!")
        if not rest:
            return {"plan": Plan(intent="offers")}
    if active and re.search(r"想取消|取消一下", text) and not re.search(r"怎么|如何|规则|流程|政策", text):
        return {"reply": reply("clarify", "你是想结束这次预订，还是查看已提交订单怎么取消？")}
    if not active and re.search(r"改成|改为|换成|换为", text) and not re.search(r"帮我|我要|[订定]|预", text):
        return {"reply": reply("text", "现在没有进行中的预订。想订什么餐？")}
    refers_to_dish = re.search(r"帮我|我要|订|预|菜|菜单|饭", text)
    bare_qty = re.fullmatch(r"(?:来|要)?\s*[0-9一二两三四五六七八九十]+\s*份[吧呀。！! ]*", text or "")
    slot_and_qty = quantity(text) is not None and meal_slot(text) and len(text) <= 12
    # “两份”需要一个有效的选择背景。尤其不能让历史页或已经放弃的选择重新生效。
    if "historyOffset" in memory and (bare_qty or slot_and_qty) and not DAY_TOKEN.search(text):
        return {"plan": Plan(intent="book")}
    if not active and not refers_to_dish and (bare_qty or slot_and_qty):
        return {"reply": reply("clarify", "想订哪道菜？可以直接说菜名。")}
    return None


register_interceptor("meal_booking", meal_intercept)
