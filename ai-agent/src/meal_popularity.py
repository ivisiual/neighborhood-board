"""Community meal trends are read-only. They are never booking candidates."""
from datetime import date, timedelta
from itertools import groupby
import re
from unicodedata import normalize

from agenttools import ToolError
from dialogue import outcome
from menu_scope import ANY_SLOT, DAY_TOKEN, EXTRA_MEAL, REPLACEMENT, SLOTS, local_today, positive_scope, service_date
from planner import OFFER_FACT, Plan, meal_slot
from popular_posts import meal_post_examples, public_title
from post_search import SPAN, post_window


FOOD = re.compile(r"吃|饭|菜|餐|美食|便当|小炒|面条|饺子|馄饨|米粉|盒饭|夜宵|宵夜|点单|哪几?道(?!题)")
# Colloquial performance predicates take 得, 的, 地 or no particle. Keep the
# adjective attached to the sales verb, so “有人卖好吃的” remains a post search.
SELLING = (
    r"(?:卖出?|售出|销)[的得地]?(?:最|更|比较|相对|较为?|还算?|挺|蛮|特别|非常|很|真|这么|那么){0,2}"
    r"(?:好(?!吃|喝|看|用|贵|便宜|像)|不错|快|多(?!少)|火|咋样|怎么样|如何)|"
    r"好卖|热卖|卖爆|走俏"
)
TREND = re.compile(
    rf"{SELLING}|最火|火爆|很火|比较火|热门|热销|爆款|畅销|抢手|最?受欢迎|人气|流行|"
    r"(?:销|销售|下单|预[订定]|点餐|点单|订单|订购)量(?:第一|(?:比较|最)?[高大多])?|"
    r"热度|排行榜?|榜单|排名|排第[一1]|top[123]?|(?:下单|预[订定]|点餐|点单|订购)份数(?:第一|高|最[高大多])|"
    r"(?:[点订定买卖抢吃]|下单|预订|订购)(?:了|的|得|过|餐|单|的人|的人数|量|份数){0,3}(?:最多|比较多|多的|多$)|"
    r"(?:最多人|很多人|好多人)(?:在|都|喜欢|爱)*(?:点|吃|订|买)"
)
NEIGHBORS = re.compile(r"大家|大伙|邻[居里]|街坊|住户|小区的人|业主|(?:小区|社区).{0,6}都(?:在|爱)")
# The ranking is public, the identities behind it are not. A short follow-up
# can request a buyer list without repeating the dish or any ranking keyword.
PRIVATE_RANK = re.compile(
    r"(?:谁|哪些人|哪几户|哪些住户|哪些邻居)(?:都|还)?(?:买|点|订|下单|预订)(?:了|过|的)|"
    r"(?:买家|卖家|购买者|下单人|点餐人|供餐人|住户|业主|邻居|顾客|订户|订餐人|的人).{0,6}"
    r"(?:名单|姓名|电话|手机号码?|微信号?|联系方式|住址|门牌|都是谁|是谁)|"
    r"(?:发我|告诉我|给我|列出|导出|帮我查).{0,18}(?:联系电话|联系方式|电话号码|微信号|门牌号)"
)
COMMON_CHOICE = re.compile(
    r"(?:都在|一般|平时|最常|常|最爱|爱|喜欢|最喜欢|都)?(?:吃|点|订|买)(?:的|了|些|点)*(?:啥|什么|哪)|"
    r"(?:都|最|比较)(?:爱|喜欢|常)(?:点|吃|订)|(?:什么|啥|哪).{0,8}(?:都在|都爱|都喜欢)(?:点|吃|订)"
)
OTHER = re.compile(
    r"怎么做|做法|教程|规则|规定|退订|取消|取餐|交接|配送|我的订单|谁家|谁在|哪个人|哪位|"
    r"小区外|周边|附近|外卖|饭店|餐厅|餐馆|帖子|发帖|拼单|拼团|团购|闲置|二手|转租|"
    r"电影|音乐|游戏|天气|火灾|着火|消防|加热|热饭|热菜|别推荐|不想看|不要看|我的预订|"
    r"哪家|谁卖|发的帖|原帖|联系方式|电话|微信号|住址|名单"
)
PERSONAL = re.compile(r"我(?:自己)?(?:的|家)?(?:最爱|最常|常|(?:点|订|买|卖|吃|预订|下单)(?:了|过|的|得|出|最))")
REVENUE = re.compile(r"营业额|销售额|销售金额|成交额|总收入|销售收入|利润|赚钱|赚了?多少钱|卖了多少钱")
BOTTOM = re.compile(r"最[低少差慢]|最不(?:受欢迎|畅销|好卖)|垫底|倒数")
SHORT_RANK = re.compile(r"(?:那|这里面|其中|这几个|哪个|哪种|哪道|哪款|哪些|什么|啥|有|是|更|的|呢|啊|呀|[?？。！!，,])*")
RECENT_MENU = re.compile(
    r"(?:请问|帮我看看|那|咱们|我们|这个|本|小区|社区|里|最近|近期|这几天|这两天|现在|今天|今晚|午餐|晚餐)*"
    r"(?:有(?:什么|啥|哪些)|有没?有)(?:好吃的|吃的|好吃的菜)(?:推荐|可以订|可订|吗|呀|呢|[？?。！!])*"
)
FOLLOW = re.compile(rf"(?:那|{REPLACEMENT}|换|改|看看|再看|只看|就看|怎么样|咋样|如何|的|呢|啊|呀|吧|[?？。！!，,])*+")
LEADER = re.compile(r"(?:那|这个|这道菜|第一名|榜首|第一个|排第一的|最火的|现在|今天|今晚|午餐|晚餐|中午|晚上)*"
                    r"(?:还能订|能订|可订|能不能订|还有|有吗|有卖|多少钱|什么价|还剩几份)(?:吗|呢|啊|[？?。！!])*")
SLOT = {"lunch": "午餐", "dinner": "晚餐", None: "餐食"}
MENU_HINT = "想看现在能订的菜，可以问「今天有什么饭」。"


# “大家最近都在点什么”要统计一段时间的预订。先在这里确定问题范围，后面 popularity_turn 才查工具。
def popularity_route(text, previous, memory, ctx):
    query = re.sub(r"\s+", "", normalize("NFKC", text)).lower()
    query = re.sub(r"((?:最)?近|过去)([一二两三0-9]+)个(月|星期|礼拜)", r"\1\2\3", query)
    original = query
    # 同时保留原句和去掉否定条件的句子。例如“不要午餐，换成晚餐”只应统计晚餐。
    query = positive_scope(query)
    ranking = TREND.search(query)
    if (ranking or previous) and PRIVATE_RANK.search(query):
        return {"plan": Plan(intent="decline")}
    if OTHER.search(query):
        return None
    if RECENT_MENU.fullmatch(query):
        return {"plan": Plan(intent="offers")}
    # 追问“第一名还能订吗”需要唯一榜首。拿到菜名后要重新查在售菜单，不能从曾经热销推断还有库存。
    if previous and LEADER.fullmatch(query):
        if previous.get("leader"):
            return {"plan": Plan(intent="offers"), "ranked_title": previous["leader"]}
        return outcome("clarify", "这次没有唯一的第一名。想查哪道菜现在能不能订？", memory)
    all_slots = ANY_SLOT.search(query)
    slot = None if all_slots else meal_slot(query)
    period = SPAN.search(query) or DAY_TOKEN.search(query)
    short = SLOTS.sub("", DAY_TOKEN.sub("", SPAN.sub("", ANY_SLOT.sub("", query))))
    if PERSONAL.search(short):
        return None
    keep = {k: v for k, v in memory.items() if k == "draftId"}
    food = FOOD.search(query) or slot
    # 按预订份数排名无法得出营业额或利润。单价与库存问题也应留给其他分支。
    if REVENUE.search(query) and (food or (previous and SHORT_RANK.fullmatch(REVENUE.sub("", short)))):
        return outcome("clarify", "目前只能按有效预订份数查看餐食热度，无法查询销售金额或利润。", keep)
    if OFFER_FACT.search(query) or re.search(r"单价|价钱|价格", query):
        return None
    # 只说“那午餐呢”需要前一轮榜单作为背景。否则一个餐次本身不能触发销量查询。
    follow = previous and (all_slots or SLOTS.search(original) or slot or period) and FOLLOW.fullmatch(short)
    # A generic "which one is popular?" requires an immediately preceding menu or ranking.
    contextual = (previous or memory.get("candidateIds")) and SHORT_RANK.fullmatch(TREND.sub("", short))
    shared = NEIGHBORS.search(query) and COMMON_CHOICE.search(query)
    if not (follow or (ranking and (food or contextual)) or
            (shared and (food or re.search(r"点(?:的|了)?(?:啥|什么)", query)))):
        return None
    if BOTTOM.search(query):
        return outcome("clarify", "只能查询有效预订份数靠前的餐食，暂时无法按销量从低到高查询。", keep)
    # A resident may repeat the full predicate when changing the slot, e.g.
    # “那午餐哪道菜卖得好？” Keep the prior range only for an explicit continuation.
    # 检查用户是否在修改同一份榜单。比如从“近三天”改到“那晚餐呢”，应当保留这三天。
    inherit = previous and (follow or contextual or re.match(rf"那|{REPLACEMENT}|再看|只看|就看", query))
    if not all_slots and not slot and SLOTS.search(original):
        return outcome("clarify", "想看午餐还是晚餐的热度？也可以说「餐次不限」。", keep)
    if EXTRA_MEAL.search(query):
        return outcome("clarify", "目前可按午餐或晚餐统计预订热度，想看看哪一餐？", keep)
    today = local_today(ctx)
    day = service_date(query, ctx)
    if day == "invalid":
        return outcome("clarify", "想查哪天的热门餐食？可以说「昨天」或「近七天」。", keep)
    # 明确某一天优先，其次解析时间段，再考虑沿用上轮范围。都没有时默认含今天的近七天。
    if day:
        start = end = date.fromisoformat(day)
    elif period:
        start, end = post_window(query, today)
    elif inherit:
        start, end = date.fromisoformat(previous["start"]), date.fromisoformat(previous["end"])
    else:
        start, end = today - timedelta(days=6), today
    # 起止日都计入，日期相减得到 30 就覆盖 31 天。超过范围或包含未来日期时先询问用户。
    if end > today or (end - start).days >= 31:
        return outcome("clarify", "只能统计截至今天、最多 31 天的预订。要看近七天的热门餐食吗？", keep)
    if not all_slots and inherit:
        slot = slot or previous["slot"]
    return {"popularity": {"start": start.isoformat(), "end": end.isoformat(), "slot": slot}, "memory": keep}


# 断点建议放在 ctx.meal_popularity。检查 start、end、slot 三个实参，比只看标题更容易发现跨轮错误。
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
        # groupby 把相邻的同名次记录归在一起。并列第一时不能替用户任选一道当作下轮的“第一名”。
        for rank, group in groupby(rows, key=lambda row: row["rank"]):
            titles = [row["title"] for row in group]
            tied = "并列" if len(titles) > 1 else ""
            lines.append(f"{tied}第 {rank} 名 · " + "、".join(titles))
            if rank == 1 and not tied:
                memory["mealPopularity"]["leader"] = titles[0]
        message = f"{label}预订榜"
        note = "按下单时间统计公开菜单的有效预订份数，已排除取消单。"
        return outcome("text", "\n".join([message, *lines, note, MENU_HINT]), memory)
    # 没有足够数据与工具临时不可用分别说明。有查帖能力时再补充公开发帖示例，不能冒充预订排行。
    reason = "暂时读不到预订排行" if unavailable else "暂无足够的预订数据来排出名次"
    examples, refs = "", []
    if "search_posts" in profile.skills:
        examples, refs = meal_post_examples(ctx, start, end, slot)
        if examples:
            reason += "，发帖次数无法反映实际销量"
    fields = {"postReferences": refs} if refs else {}
    return outcome("text", f"{label}{reason}。" + examples + "\n" + MENU_HINT, memory, **fields)
