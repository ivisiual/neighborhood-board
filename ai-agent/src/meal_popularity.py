"""Community meal trends are read-only. They are never booking candidates."""
from datetime import date, timedelta
from itertools import groupby
import re
from unicodedata import normalize

from agenttools import ToolError
from dialogue import outcome
from menu_scope import ANY_SLOT, DAY_TOKEN, EXTRA_MEAL, REPLACEMENT, SLOTS, local_today, positive_scope, service_date
from planner import Plan, meal_slot
from popular_posts import meal_post_examples, public_title
from post_search import SPAN, post_window


FOOD = re.compile(r"吃|饭|菜|餐|美食|便当|小炒|面条|饺子|馄饨|米粉|盒饭|夜宵|宵夜")
TREND = re.compile(
    r"最火|火爆|很火|比较火|热门|热销|爆款|畅销|抢手|卖得?好|最?受欢迎|人气|流行|卖[的得]?最[好快]|"
    r"销量|热度|排行榜?|榜单|排名|排第[一1]|top[123]?|(?:下单|预[订定]|点餐|点单|订购)(?:量|份数)(?:第一|高|最[高大多])|"
    r"(?:[点订定买卖抢吃]|下单|预订|订购)(?:了|的|得|过|餐|单|的人|的人数|量|份数){0,3}(?:最多|比较多|多的|多$)|"
    r"(?:最多人|很多人|好多人)(?:在|都|喜欢|爱)*(?:点|吃|订|买)"
)
NEIGHBORS = re.compile(r"大家|大伙|邻[居里]|街坊|住户|小区的人|业主|(?:小区|社区).{0,6}都(?:在|爱)")
COMMON_CHOICE = re.compile(
    r"(?:都在|一般|平时|最常|常|最爱|爱|喜欢|最喜欢|都)?(?:吃|点|订|买)(?:的|了|些|点)*(?:啥|什么|哪)|"
    r"(?:都|最|比较)(?:爱|喜欢|常)(?:点|吃|订)|(?:什么|啥|哪).{0,8}(?:都在|都爱|都喜欢)(?:点|吃|订)"
)
OTHER = re.compile(
    r"怎么做|做法|教程|规则|规定|退订|取消|取餐|交接|配送|我的订单|谁家|谁在|哪个人|哪位|"
    r"小区外|周边|附近|外卖|饭店|餐厅|餐馆|哪家店|帖子|发帖|拼单|拼团|团购|闲置|二手|转租|"
    r"电影|音乐|游戏|天气|火灾|着火|消防|加热|热饭|热菜|别推荐|不想看|不要看|我的预订|我(?:最爱|最常|常|点得|订得)"
)
SHORT_RANK = re.compile(r"(?:那|这里面|其中|这几个|哪个|哪种|哪道|哪款|什么|啥|更|的|呢|啊|呀|[?？。！!])*")
RECENT_MENU = re.compile(
    r"(?:请问|帮我看看|那|咱们|我们|这个|本|小区|社区|里|最近|近期|这几天|这两天|现在|今天|今晚|午餐|晚餐)*"
    r"(?:有(?:什么|啥|哪些)|有没?有)(?:好吃的|吃的|好吃的菜)(?:推荐|可以订|可订|吗|呀|呢|[？?。！!])*"
)
FOLLOW = re.compile(rf"(?:那|{REPLACEMENT}|换|改|看看|再看|只看|就看|的|呢|啊|呀|吧|[?？。！!，,])*+")
LEADER = re.compile(r"(?:那|这个|这道菜|第一名|榜首|第一个|排第一的|最火的|现在|今天|今晚|午餐|晚餐|中午|晚上)*"
                    r"(?:还能订|能订|可订|能不能订|还有|有吗|有卖|多少钱|什么价|还剩几份)(?:吗|呢|啊|[？?。！!])*")
SLOT = {"lunch": "午餐", "dinner": "晚餐", None: "餐食"}
MENU_HINT = "想看现在能订的菜，可以问「今天有什么饭」。"


def popularity_route(text, previous, memory, ctx):
    query = re.sub(r"\s+", "", normalize("NFKC", text)).lower()
    query = re.sub(r"((?:最)?近|过去)([一二两三0-9]+)个(月|星期|礼拜)", r"\1\2\3", query)
    original = query
    query = positive_scope(query)
    if OTHER.search(query):
        return None
    if RECENT_MENU.fullmatch(query):
        return {"plan": Plan(intent="offers")}
    if previous and LEADER.fullmatch(query):
        if previous.get("leader"):
            return {"plan": Plan(intent="offers"), "ranked_title": previous["leader"]}
        return outcome("clarify", "这次没有唯一的第一名。想查哪道菜现在能不能订？", memory)
    all_slots = ANY_SLOT.search(query)
    slot = None if all_slots else meal_slot(query)
    period = SPAN.search(query) or DAY_TOKEN.search(query)
    short = SLOTS.sub("", DAY_TOKEN.sub("", SPAN.sub("", ANY_SLOT.sub("", query))))
    follow = previous and (all_slots or SLOTS.search(original) or slot or period) and FOLLOW.fullmatch(short)
    ranking = TREND.search(query)
    food = FOOD.search(query) or slot
    # A generic "which one is popular?" requires an immediately preceding menu or ranking.
    contextual = (previous or memory.get("candidateIds")) and SHORT_RANK.fullmatch(TREND.sub("", short))
    shared = NEIGHBORS.search(query) and COMMON_CHOICE.search(query)
    if not (follow or (ranking and (food or contextual)) or
            (shared and (food or re.search(r"点(?:的|了)?(?:啥|什么)", query)))):
        return None
    keep = {k: v for k, v in memory.items() if k == "draftId"}
    if not all_slots and not slot and SLOTS.search(original):
        return outcome("clarify", "想看午餐还是晚餐的热度？也可以说「餐次不限」。", keep)
    if EXTRA_MEAL.search(query):
        return outcome("clarify", "目前可按午餐或晚餐统计预订热度，想看看哪一餐？", keep)
    today = local_today(ctx)
    day = service_date(query, ctx)
    if day == "invalid":
        return outcome("clarify", "想查哪天的热门餐食？可以说「昨天」或「近七天」。", keep)
    if day:
        start = end = date.fromisoformat(day)
    elif period:
        start, end = post_window(query, today)
    elif follow or (contextual and previous):
        start, end = date.fromisoformat(previous["start"]), date.fromisoformat(previous["end"])
    else:
        start, end = today - timedelta(days=6), today
    if end > today or (end - start).days >= 31:
        return outcome("clarify", "只能统计截至今天、最多 31 天的预订。要看近七天的热门餐食吗？", keep)
    if not all_slots and (follow or (contextual and previous)):
        slot = slot or previous["slot"]
    return {"popularity": {"start": start.isoformat(), "end": end.isoformat(), "slot": slot}, "memory": keep}


def popularity_turn(state, profile):
    ctx, scope = state["context"], state["popularity"]
    start, end, slot = date.fromisoformat(scope["start"]), date.fromisoformat(scope["end"]), scope["slot"]
    memory = {**state["memory"], "mealPopularity": dict(scope)}
    span = str(start) if start == end else f"{start} 至 {end}"
    demo = "【演示数据】" if getattr(ctx, "demo", False) else ""
    label = f"{demo}{span}，本小区{SLOT[slot]}"
    unavailable = False
    try:
        rows = ctx.meal_popularity(start, end, slot)
    except ToolError as exc:
        if exc.status < 500 and exc.status != 404:
            raise
        rows, unavailable = [], True
    if rows and all(public_title(row["title"]) for row in rows):
        lines = []
        for rank, group in groupby(rows, key=lambda row: row["rank"]):
            titles = [row["title"] for row in group]
            tied = "并列" if len(titles) > 1 else ""
            lines.append(f"{tied}第 {rank} 名 · " + "、".join(titles))
            if rank == 1 and not tied:
                memory["mealPopularity"]["leader"] = titles[0]
        message = f"{label}预订榜"
        note = "按下单时间统计公开菜单的有效预订份数，已排除取消单。"
        return outcome("text", "\n".join([message, *lines, note, MENU_HINT]), memory)
    reason = "暂时读不到预订排行" if unavailable else "暂无足够的预订数据来排出名次"
    examples, refs = "", []
    if "search_posts" in profile.skills:
        examples, refs = meal_post_examples(ctx, start, end, slot)
    fields = {"postReferences": refs} if refs else {}
    return outcome("text", f"{label}{reason}。" + examples + "\n" + MENU_HINT, memory, **fields)
