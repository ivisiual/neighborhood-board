"""Meal booking workflow. Enabled only when a profile declares it."""

import re
from dataclasses import asdict
from datetime import timedelta

from capabilities import SKILL_ANCHORS, register_interceptor
from dialogue import NON_MENU_SUBJECT, POLICY_OBJECT, REQUEST_BREAK, external_reply, outcome, preserved, reply
from preferences import personalize
from menu_filters import MenuFilters, parse_menu_update
from menu_scope import (
    DAY_TOKEN, MORE, PERIOD_LABELS, apply_scope, extra_period, has_menu_context, local_today, menu_detail,
    menu_scope_followup, service_date,
)
from planner import BOOKING, MENU_ORDINAL, NUMBERS, QUANTITY, Plan, authoritative_intent, meal_slot, quantity


GENERIC_PIECES = {"米饭", "套餐", "一份", "这个", "午餐", "晚餐", "晚饭", "午饭", "餐食", "菜单", "什么", "怎么"}
PRICE = re.compile(r"多少钱|什么价|啥价|几块|卖多少|价格|价钱|单价")
STOCK = re.compile(r"还(?:有|剩)|几份|余量|库存|售罄|卖光")
FOLLOWUP = re.compile(
    r"(?:我要|就要|来|选|改成|要|那就|订)?"
    r"[零一二两三四五六七八九十0-9午晚餐饭上中今天明日年月号份碗.、，,和共 \-]+[吧呀。！!]?"
)
ABANDON = re.compile(
    r"不是(?:要|想|让你|叫你)(?:帮我)?(?:预[订定]|下单|订饭|订餐)|"
    r"(?:先不|不要|不用|不想|(?<!分)(?<!特)别)(?:再|真的?|直接|自动)?(?:你)?(?:(?:帮|替|给)我)?(?:直接|自动)?(?:预[订定]|[订定](?!单)|下单|来(?=[零一二两三四五六七八九十0-9]))|"
    r"(?:这份|这个|那个)?先?不订了|(?:不要|不用|不想)这份|^算了[。！!]?$|^取消(?:预订)?[。！!]?$"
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
    r"改成|改为|换成|换为|这个|那个|这份|那份|请|选|来|要|吧|呀|[，,、。！!\s])+"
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


def menu_period_turn(text, memory, pending, ctx, *, can_search_posts):
    """Only an explicit switch or a reply to our last suggestion may choose an alternative."""
    if pending:
        if DECLINE_MENU.fullmatch(text):
            keep = {"draftId": memory["draftId"]} if memory.get("draftId") else {}
            return outcome("text", "好，先不查了。", keep)
        if ACCEPT_MENU.fullmatch(text):
            if pending["next"] == "posts":
                if not can_search_posts:
                    return None
                label = PERIOD_LABELS[pending["period"]]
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
    previous_day = memory.get("menuScope", {}).get("date") or memory.get("date")
    day = service_date(text, ctx) or previous_day
    keep = {"draftId": memory["draftId"]} if memory.get("draftId") else {}
    if day == "invalid":
        return outcome("clarify", "想看哪一天的菜单？请告诉我一个有效的日期。", keep)
    keep["menuScope"] = {"date": day} if day else {}
    filters = parse_menu_update(text).apply(MenuFilters(**memory.get("menuFilters", {})))
    if filters.active:
        keep["menuFilters"] = asdict(filters)
    when = day_label(day, local_today(ctx)) + "的" if day else ""
    if period == "afternoon":
        return outcome("clarify", f"下午想看哪一餐？我可以查{when}午餐或晚餐。", keep)
    label = PERIOD_LABELS[period]
    # A second request for the same meal is a reason to offer a different source.
    # Never silently turn today's menu query into a historical listing search.
    if (pending and period == pending["period"] and day == previous_day
            and can_search_posts and not filters.active):
        keep["menuPeriod"] = {"period": period, "next": "posts"}
        return outcome("text", f"你想找的是{when}{label}。预订菜单只列午餐和晚餐，"
                       f"要我找找最近一周邻居发的{label}帖子吗？", keep)
    alternative = "dinner" if period in ("late", "tea") else "lunch"
    keep["menuPeriod"] = {"period": period, "next": alternative}
    condition = f"按「{filters.describe()}」" if filters.active else ""
    return outcome("text", f"我这边只能查午餐和晚餐，查不到{when}{label}。"
                   f"要{condition}看看{when}{SLOT_NAME[alternative]}吗？", keep)


def visible_offers(rows, slot, day):
    return [row for row in rows if row["remainingQty"] > 0
            and (not slot or slot in row["slots"]) and (not day or day == row["serviceDate"])]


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


def named_menu_reply(text, memory):
    """A quantity and meal slot (or explicit choice) can answer the last menu prompt."""
    explicit = BOOKING.search(text)
    if not (memory.get("candidateIds") or explicit) or quantity(text) is None:
        return False
    if not (meal_slot(text) or explicit or re.search(r"我选|就选|选择|我要|就要", text)):
        return False
    # Ordinals and information requests use their own routes.
    if (PRICE.search(text) or STOCK.search(text) or
            re.search(r"第.{1,4}[个份项种道款]|只想|看看|请问|多少|能否|是否|可以|吗|么|呢|[？?]", text)):
        return False
    return bool(CHOICE_PARTS.sub("", text))


def selected_offer(text, rows, memory):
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
        index = NUMBERS.get(token, int(token) if token.isdecimal() and len(token) <= 3 else 0)
        ids = memory.get("candidateIds", [])
        if 0 < index <= len(ids):
            return [row for row in rows if row["offerId"] == ids[index - 1]]
        return []
    named = matching_offers(text, rows)
    if named:
        return named
    if memory.get("offerId") and not foreign_dish(text, rows):
        continuing = quantity(text) is not None or meal_slot(text) or re.search(r"改成|改为|换成|换为", text)
        if continuing or FOLLOWUP.fullmatch(text.strip()):
            kept = [row for row in rows if row["offerId"] == memory["offerId"]]
            if kept:
                return kept
    return []


def yuan(amount):
    return f"{amount / 100:.2f}"


def slot_label(row):
    return "、".join(SLOT_NAME.get(slot, slot) for slot in row["slots"])


def describe_offers(text, rows, memory):
    named = matching_offers(text, rows)
    if not named and memory.get("offerId") and re.search(r"这份|这个|这道", text):
        named = [row for row in rows if row["offerId"] == memory["offerId"]]
    if PRICE.search(text):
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


def offers_turn(state, profile):
    text = state["text"]
    previous = state["memory"]
    ranked_title = state.get("ranked_title")
    title = ranked_title or state.get("menu_title")
    if title:
        previous = {k: v for k, v in previous.items() if k == "draftId"}
    memory = preserved(previous, profile)
    update = parse_menu_update(text)
    old_filters = MenuFilters(**previous.get("menuFilters", {}))
    more = bool(MORE.fullmatch(text) and ("candidateIds" in previous or "historyOffset" in previous
                                          or previous.get("menuScope") or previous.get("menuFilters")))
    referenced_detail = "candidateIds" in previous and menu_detail(text, previous)
    detail = referenced_detail or (old_filters.active and not update.active and (
        PRICE.search(text) or re.search(r"还剩|几份|余量|库存|售罄|卖光", text)
    ))
    continuing = (update.active or more or detail or menu_scope_followup(text)
                  or ("historyOffset" in previous and menu_detail(text, previous)))
    scope = apply_scope(text, previous.get("menuScope", {}) if continuing else {}, state["context"])
    if scope is None:
        return outcome("clarify", "想看哪一天、哪一餐？请告诉我一个有效的供餐日期和餐次。", previous)
    filters = update.apply(old_filters) if continuing else MenuFilters()
    if (filters.active or old_filters.active) and not (detail and previous.get("booking")):
        # A new shortlist supersedes any unfinished choice; an existing quote
        # remains independently confirmable from its original card.
        memory = {"draftId": previous["draftId"]} if previous.get("draftId") else {}
    if scope:
        memory["menuScope"] = scope
    ctx = state["context"]
    day = scope.get("date")
    today = local_today(ctx).isoformat()
    history_detail = text if "historyOffset" in previous and menu_detail(text, previous) else ""
    if day and (day < today or (day == today and "historyOffset" in previous and (more or history_detail))):
        return history_turn(scope, filters, ctx.menu_history(day), previous,
                            more=more, today=day == today, detail=history_detail)
    rows = visible_offers(ctx.offers(day=day, slot=scope.get("slot")), scope.get("slot"), day)
    if day == today and not rows and not title and not detail:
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
    if filters.active:
        memory["menuFilters"] = asdict(filters)
        rows = sorted((row for row in available if filters.matches(row)), key=lambda row: row["serviceDate"])
    note = ""
    prefs = getattr(state["context"], "preferences", None)
    if prefs is not None and rows and not (detail or title or filters.diet or update.clear_diet):
        rows, note = personalize(rows, prefs.read())
        if not rows:
            return outcome("offers", note + "这次没有合适的菜。可以说“查看我的偏好”。", memory, offers=[])
    if detail:
        displayed = previous.get("candidateIds", ())
        rows = [row for row in rows if row["offerId"] in displayed]
        if MENU_ORDINAL.search(text) or any(title in text for title in previous.get("menuTitles", ())):
            rows = selected_offer(text, rows, previous)
        if not rows:
            return outcome("offers", "刚才的列表里找不到对应的可订菜品了，要再看看菜单吗？",
                           previous, offers=[])
    if more:
        # Keep stable IDs across pages even when an offer sells out or the live order changes.
        seen = set(previous.get("menuSeen", ())) | set(previous.get("candidateIds", ()))
        rows = [row for row in rows if row["offerId"] not in seen]
        if not rows:
            return menu_exhausted(scope, previous)
        memory["menuSeen"] = sorted(seen)
    if filters.active and not detail:
        shown = rows[:10]
        memory["menuTitles"] = [row["title"] for row in shown]
        memory["candidateIds"] = [row["offerId"] for row in shown]
        message = describe_recommendations(filters, shown, scope, local_today(state["context"]), available)
        if not shown and old_filters.active and (filters.min_fen, filters.max_fen) != (old_filters.min_fen, old_filters.max_fen):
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
    memory["menuTitles"] = [row["title"] for row in shown]
    memory["candidateIds"] = [row["offerId"] for row in shown]
    return outcome("offers", note + message, memory, offers=shown)


def orders_turn(state, profile):
    rows = state["context"].my_orders()
    if len(rows) == 1 and rows[0].get("status") in ORDER_STATE:
        text = f"查到 1 笔订单，状态是{ORDER_STATE[rows[0]['status']]}。"
    elif rows:
        text = "以下是你的订单。"
    else:
        text = "当前没有查到你的订单。"
    return outcome("orders", text, preserved(state["memory"], profile), orders=rows)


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


def book_turn(state, profile):
    del profile
    text, ctx = state["text"], state["context"]
    old = state["memory"]
    plan = state["plan"]
    # Last line of defence when a mixed request or planner bypasses the menu prompt.
    if extra_period(text, browsing=True):
        return outcome("clarify", "目前只能预订午餐或晚餐。请选好餐次再告诉我菜名和份数。")
    # The model cannot invent an order quantity or slot. Require evidence from this turn or memory.
    explicit_qty, explicit_slot = quantity(text), meal_slot(text)
    if plan.qty is not None and explicit_qty != plan.qty:
        return outcome("clarify", "请用「两份」或「2 份」这样的格式告诉我份数。", old)
    qty = explicit_qty if explicit_qty is not None else old.get("qty")
    scope = old.get("menuScope", {})
    slot = explicit_slot or old.get("slot") or scope.get("slot")
    day = service_date(text, ctx) or old.get("date") or scope.get("date")
    if day and day != "invalid" and (day < local_today(ctx).isoformat()
                                    or ("historyOffset" in old and day == scope.get("date"))):
        if day == scope.get("date") and "historyOffset" in old:
            return outcome("text", f"{day} 的这份菜单仅供回顾，不能预订。要看看可订的菜单吗？", old)
        keep = {"menuScope": {"date": day}, "historyOffset": 0}
        if old.get("draftId"):
            keep["draftId"] = old["draftId"]
        return outcome("text", f"{day} 的这次供餐已结束，不能预订。要看看可订的菜单吗？", keep)
    memory = {"booking": True, **{k: v for k, v in (("qty", qty), ("slot", slot), ("date", day)) if v is not None}}
    if "menuFilters" in old:
        memory.update(menuFilters=old["menuFilters"], candidateIds=old.get("candidateIds", []), menuScope=scope)
    if qty is not None and not 1 <= qty <= 5:
        memory = {**old, **memory}
        memory.pop("qty", None)
        return outcome("clarify", "每单可订 1 至 5 份，请重新选择整数份数。", memory)
    if day == "invalid":
        memory.pop("date", None)
        return outcome("clarify", "请提供有效的供餐日期。", memory)
    rows = visible_offers(ctx.offers(day=day, slot=slot), slot, day)
    if "menuFilters" in old:
        # Recheck live price, diet and stock before drafting. A replacement offer
        # or one outside the last ten displayed cards cannot take an ordinal's place.
        filters = MenuFilters(**old["menuFilters"])
        live = {row["offerId"]: row for row in rows if filters.matches(row)}
        rows = [live[key] for key in old.get("candidateIds", ()) if key in live]
        if not rows:
            memory.pop("booking")
            memory["candidateIds"] = []
            return outcome("offers", "上次列出的菜现在都不符合条件了，要调整预算或再看看菜单吗？",
                           memory, offers=[])
    selected = selected_offer(text, rows, old)
    if len(selected) != 1:
        choices = (selected or rows)[:10]
        if not choices:
            return outcome("offers", "当前条件下没有可预订餐食，请返回餐食列表重新选择。", offers=[])
        memory["candidateIds"] = [row["offerId"] for row in choices]
        return outcome("clarify", "请选择要预订的菜品，例如回复「第一个」。", memory, offers=choices)
    offer = selected[0]
    memory.update(offerId=offer["offerId"], date=offer["serviceDate"])
    if not slot and len(offer["slots"]) == 1:
        slot = offer["slots"][0]
    if slot:
        memory["slot"] = slot
    if not slot:
        return outcome("clarify", "你要订午餐还是晚餐？", memory)
    if qty is None:
        return outcome("clarify", f"你想订几份{offer['title']}？每单可选 1 至 5 份。", memory)
    if qty > offer["remainingQty"]:
        memory.pop("qty", None)
        return outcome("clarify", f"当前还可订 {offer['remainingQty']} 份，请重新选择份数。", memory)
    draft = ctx.create_draft(offer["offerId"], slot, qty)
    return outcome("draft", "请核对以下报价和取餐信息，线下结算。点击小程序确认卡才会提交订单。",
                   {"draftId": draft["draftId"]}, draft=draft)


def guard_omitted_booking(omitted_parts):
    """Honor a meal-booking veto even when its condition was removed as out of scope."""
    for part in omitted_parts:
        for stop in ABANDON.finditer(part):
            if OBJECT_BEFORE_STOP.search(part[:stop.start()]) or OBJECT_AFTER_STOP.match(part[stop.end():]):
                continue
            return {"reply": reply("text", "好的，这次先不预订。"), "forget_booking": True}
    return None


def meal_intercept(text, memory, profile):
    active = bool(memory.get("booking") or memory.get("offerId") or memory.get("candidateIds"))
    stop = ABANDON.search(text)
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
    if browsing_meals:
        # Drop any unfinished selection, but browsing a new menu does not cancel a previous quote.
        keep = {"draftId": memory["draftId"]} if memory.get("draftId") else {}
        return {"plan": Plan(intent="offers"), "memory": keep}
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
    if "historyOffset" in memory and (bare_qty or slot_and_qty) and not DAY_TOKEN.search(text):
        return {"plan": Plan(intent="book")}
    if not active and not refers_to_dish and (bare_qty or slot_and_qty):
        return {"reply": reply("clarify", "想订哪道菜？可以直接说菜名。")}
    return None


register_interceptor("meal_booking", meal_intercept)
