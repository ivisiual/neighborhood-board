"""Short-lived filters for the current resident's orders, never the public menu."""
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from dialogue import outcome
from menu_filters import MenuFilters, is_filter_followup, parse_menu_update
from menu_scope import DAY_TOKEN, service_date
from planner import Plan


SHANGHAI = ZoneInfo("Asia/Shanghai")
STATUS = {"已交接": "COMPLETED", "已完成": "COMPLETED", "已取消": "CANCELLED",
          "待交接": "SUBMITTED", "已提交": "SUBMITTED", "全部状态": None}
STATE = re.compile("|".join(STATUS))
FILLER = re.compile(r"(?:那|改成|换成|改查|只看|只查|看看?|查(?:一下|看)?|请|帮我|我|自己|本人|"
                    r"有没?有|有|哪些|什么|下的|的|呢|吗|啊|吧|[，,?？。！!])*")


def order_query(text, previous, ctx):
    """Only a named personal query or a follow-up may reach the buyer tool."""
    text = re.sub(r"\s+", "", text)
    explicit = "订单" in text and ("我" in text or "本人" in text)
    if not explicit and previous is None:
        return None
    if re.fullmatch(r"(?:那|查看|查|看看?|我|的)*(?:全部|所有|都有哪些)的?订单[呢吧吗？?。]*", text):
        return {"plan": Plan(intent="orders"), "order_scope": {}}
    day = service_date(text, ctx)
    status = STATE.findall(text)
    update = parse_menu_update(text)
    price = update.values.min_fen is not None or update.values.max_fen is not None or update.clear_price
    if not (day or status or price):
        return None
    rest = STATE.sub("", DAY_TOKEN.sub("", text)).replace("订单", "")
    if price:
        rest = re.sub(r"^(?:那|我|本人|自己|帮我|看|查|只看|有没?有|有)*", "", rest).rstrip("的呀呢吗？?。")
        if not is_filter_followup(rest) or update.values.diet or update.pause_preferences:
            return None
    elif not FILLER.fullmatch(rest):
        return None
    if day == "invalid" or len(status) > 1:
        return outcome("clarify", "请指定一个有效下单日期和一种订单状态。", {"orderScope": previous or {}})
    scope = {} if explicit else dict(previous)
    if day:
        scope["date"] = day
    if status:
        scope["status"] = STATUS[status[0]]
    if price:
        bounds = update.apply(MenuFilters(scope.get("min"), scope.get("max")))
        scope.update(min=bounds.min_fen, max=bounds.max_fen)
    return {"plan": Plan(intent="orders"), "order_scope": scope}


def _order_day(row):
    try:
        stamp = datetime.fromisoformat(row.get("createdAt"))
        if stamp.tzinfo is not None:
            return stamp.astimezone(SHANGHAI).date().isoformat()
    except (ValueError, TypeError, OverflowError):
        pass
    return None


def current_orders(rows, scope):
    # 同一笔订单的多份金额应按整单快照过滤。只记筛选条件，每次重查当前状态。
    day, status = scope.get("date"), scope.get("status")
    low, high = scope.get("min"), scope.get("max")
    return [r for r in rows
            if (not day or _order_day(r) == day)
            and (not status or r.get("status") == status)
            and (low is None or r["totalFen"] >= low) and (high is None or r["totalFen"] <= high)]
