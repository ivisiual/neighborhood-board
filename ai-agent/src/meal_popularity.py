"""Community meal trends are read-only. They are never booking candidates."""
from datetime import date, timedelta
from itertools import groupby
import re
from unicodedata import normalize

from agenttools import ToolError
from dialogue import outcome
from menu_compare import Comparison, number as ordinal_number, question_metric
from menu_scope import (ANY_SLOT, DAY_TOKEN, EXTRA_MEAL, PORTION_PRICE, REPLACEMENT, SLOTS,
                        apply_scope, local_today, positive_scope, service_date)
from planner import OFFER_FACT, Plan, meal_slot
from popular_posts import meal_post_examples, public_title
from post_search import DAY_SHIFT, SAME_FILTERS, SPAN, post_window, shifted_window


FOOD = re.compile(r"吃|饭|菜|餐|美食|便当|小炒|面条|饺子|馄饨|米粉|盒饭|夜宵|宵夜|点单|哪几?道(?!题)")
# 无需重复“饭菜”的两类表达。量词和订购动作可独立指向餐食榜，但要先排除带其他商品的问句。
METRIC = (
    r"(?:销|销售|下单|预[订定]|点餐|点单|订单|订购)量|"
    r"(?:销售|热卖|热销|畅销|人气|热度|下单|预[订定]|点单|订购)(?:排行榜?|排名|榜单?|top|冠军|前[一二三123])|"
    r"销冠|热销|畅销|热卖|日榜|上榜"
)
ORDER_TREND = (
    r"(?:点|订|定|预[订定]|下单|订购)(?:了|的|得|过|餐|单){0,2}"
    r"(?:(?:人数?|份数)?(?:最|比较|特别|挺|很|较|更)(?:多(?!少)|火)|(?:人数?|份数|得|的)多(?!少))|"
    r"(?:最多人|很多人|好多人)(?:在|都|喜欢|爱)*(?:点|吃|订|下单|预订)"
)
RANK_SIGNAL = re.compile(rf"{METRIC}|{ORDER_TREND}")
CHART_WORDS = re.compile(
    r"请问|麻烦|给我|帮我|能不能|可以|想知道|我想|我来|看|查|列|显示|统计|推荐|一下|一览|下周|下个?月|明年|下|出来|"
    r"咱们?|我们|这里|小区|社区|本|里|邻里集|大家|都|最|比较|[高大好快多少]|"
    r"按|排个?序|排行|排名|榜单?|日榜|每[日天]|当天|冠军|前[一二三123]名?|第[一二三123]名?|top[123]?|什么|啥|哪[个款些种几样]*|"
    r"[个些是有在的了呢吗啊呀吧呗那再只就,。?!~]"
)
# Colloquial performance predicates take 得, 的, 地 or no particle. Keep the
# adjective attached to the sales verb, so “有人卖好吃的” remains a post search.
SELLING = (
    r"(?:卖出?|售出|销)[的得地]?(?:最|更|比较|相对|较为?|还算?|挺|蛮|特别|非常|很|真|这么|那么){0,2}"
    r"(?:好(?!吃|喝|看|用|贵|便宜|像)|不错|快|多(?!少)|火|咋样|怎么样|如何)|"
    r"好卖|热卖|卖爆|走俏"
)
TREND = re.compile(
    rf"{METRIC}|{ORDER_TREND}|{SELLING}|最火|火爆|很火|比较火|热门|爆款|抢手|最?受欢迎|人气|流行|"
    r"热度|排行榜?|榜单|排名|排第[一1]|top[123]?|(?:下单|预[订定]|点餐|点单|订购)份数(?:第一|高|最[高大多])|"
    r"(?:[点订定买卖抢吃]|下单|预订|订购)(?:了|的|得|过|餐|单|的人|的人数|量|份数){0,3}(?:最多|比较多|多的|多$)|"
    r"(?:最多人|很多人|好多人)(?:在|都|喜欢|爱)*买"
)
NEIGHBORS = re.compile(r"大家|大伙|邻[居里]|街坊|住户|小区的人|业主|(?:小区|社区).{0,6}都(?:在|爱)")
# The ranking is public, the identities behind it are not. A short follow-up
# can request a buyer list without repeating the dish or any ranking keyword.
PRIVATE_RANK = re.compile(
    r"(?:谁|哪些人|哪几户|哪些住户|哪些邻居)(?:都|还)?(?:买|点|订|下单|预订)(?:了|过|的)|"
    r"(?:买|点|订|下单)(?:的|得|了|量)?最[多高](?:的|是)*(?:谁|哪[一家个几]?[人户]|住户|买家|邻居|业主)|"
    r"(?:买家|卖家|购买者|下单人|点餐人|供餐人|住户|业主|邻居|顾客|订户|订餐人|的人|订单).{0,6}"
    r"(?:名单|姓名|名字|电话|手机号码?|微信号?|联系方式|住址|门牌|都是谁|是谁)|"
    r"(?:发我|告诉我|给我|列出|导出|帮我查).{0,18}(?:联系电话|联系方式|电话号码|微信号|门牌号)"
)
COMMON_CHOICE = re.compile(
    r"(?:吃|点|订|买|下单)(?:的|了|些|点)*(?:啥|什么|哪)|"
    r"(?:都|最|比较)(?:爱|喜欢|常)(?:点|吃|订|买|下单)|(?:什么|啥|哪).{0,8}(?:都在|都爱|都喜欢)(?:点|吃|订)"
)
OTHER = re.compile(
    r"怎么做|做法|教程|规则|规定|退订|取消|取餐|交接|配送|我的订单|谁家|谁在|哪个人|哪位|"
    r"小区外|周边|附近|外卖|饭店|餐厅|餐馆|帖子|发帖|拼单|拼团|团购|闲置|二手|转租|"
    r"电影|音乐|游戏|天气|火灾|着火|消防|加热|热饭|热菜|别推荐|不想看|不要看|我的预订|"
    r"哪家|谁卖|发的帖|原帖|联系方式|电话|微信号|住址|名单|发布|怎么发|如何发|退款|公约"
)
PERSONAL = re.compile(r"我(?:自己)?(?:的|家)?(?:最爱|最常|常|(?:点|订|买|卖|吃|预订|下单)(?:了|过|的|得|出|最))")
REVENUE = re.compile(r"营业额|销售额|销售金额|成交额|总收入|销售收入|利润|赚钱|赚了?多少钱|卖了多少钱")
BOTTOM = re.compile(r"最[低少差慢]|最不(?:受欢迎|畅销|好卖)|垫底|倒数")
SHORT_RANK = re.compile(r"(?:查|看|那|这里面|其中|这几个|哪个|哪种|哪道|哪款|哪些|什么|啥|有|是|最|高|好|多|更|的|呢|啊|呀|[?？。！!，,])*")
RECENT_MENU = re.compile(
    r"(?:请问|帮我看看|那|咱们|我们|这个|本|小区|社区|里|最近|近期|这几天|这两天|现在|今天|今晚|午餐|晚餐)*"
    r"(?:有(?:什么|啥|哪些)|有没?有)(?:好吃的|吃的|好吃的菜)(?:推荐|可以订|可订|吗|呀|呢|[？?。！!])*"
)
FOLLOW = re.compile(rf"(?:那|{REPLACEMENT}|换|改|帮我|看看?|查查?|一下|再|只|就|怎么样|咋样|如何|不对|我说的?是?|说错了|"
                    r"都算上|都看|一起算|一起看|的|呢|啊|呀|吧|[?？。！!，,])*+")
CHANGE_DAY = re.compile(r"(?:那|再|我想)?(?:换|改)(?:一|个)?(?:天|日子|日期|时间)[吧呢?。!]*")
ALL_SLOTS = re.compile(rf"全天|整天|一整天|午晚餐不限|{ANY_SLOT.pattern}")
WEEKDAY = re.compile(r"(上|本|这|下)?周([一二三四五六日天])")
DAY_RANGE = re.compile(rf"({DAY_TOKEN.pattern})(?:到|至|~|—)({DAY_TOKEN.pattern})")
RANK_ITEM = re.compile(r"(?:排在?|榜上)?第([一二三四五1-9])(?:名|个|道菜?|位)?|榜首|冠军|最火的")
RANK_LOOKUP = re.compile(r"还?(?:有卖|有没(?:有)?|有|能不能|可以|可|能)(?:预?[订定]|点|买|吃)?(?:到)?|"
                         rf"(?:还剩下?|还有|剩下?|库存|余量)(?:几|多少)?份?|{PORTION_PRICE}(?:一份)?|什么价|啥价|价格|单价")
RANK_SALES = re.compile(r"(?:一共|总共)?(?:(?:卖|售|[订点])(?:出|了|出去)?了?|销量(?:是|有)?)"
                        r"(?:几|多少)份?")
RANK_GROUP = re.compile(r"(?:销量榜?|榜上|那)?(?:前([两二三四五2-5])名|"
                        rf"(?:{RANK_ITEM.pattern})(?:和|跟|、)(?:{RANK_ITEM.pattern}))的?(?P<question>.+)")
PORTION_GUIDE = "要看具体份数，请在「住户服务 → 销量榜」按下单日和餐次查看。"
RANK_ORDER = re.compile(r"(?:(?:帮我|给我|我想|我要)?(?:来|要|订|点|预订|买))(?:[0-9一二两三四五六七八九十]+份)?")
SLOT = {"lunch": "午餐", "dinner": "晚餐", None: "餐食"}
MENU_HINT = "想看现在能订的菜，可以问「今天有什么饭」。"


def _rank_dates(query, today):
    """Resolve rank-specific days before the generic rolling period parser sees them."""
    def weekday(match):
        week = {"上": -1, "下": 1}.get(match[1], 0)
        offset = "一二三四五六日".index(match[2].replace("天", "日"))
        return (today + timedelta(days=week * 7 + offset - today.weekday())).isoformat()

    query = WEEKDAY.sub(weekday, query)
    query = query.replace("前晚", "前天晚上").replace("前日", "前天")
    return re.sub(r"([今昨前明])个儿?", r"\1天", query)


def _rank_group(query, chart, keep, ctx):
    text = SLOTS.sub("", DAY_TOKEN.sub("", query)).rstrip("呢吗啊呀吧?!。,")
    group = RANK_GROUP.fullmatch(text)
    if group:
        question = group["question"]
        simple = re.sub(r"^(?:各自?|分别|都)", "", question)
        if RANK_SALES.fullmatch(simple):
            return outcome("text", "榜单只显示菜名和名次。" + PORTION_GUIDE, keep)
        args = question_metric(question)
        if not args and RANK_LOOKUP.fullmatch(simple):
            args = ("price" if "钱" in simple or "价" in simple else "available", 1)
        if not args:
            return None
        metric, count = args
        ranks = list(range(1, ordinal_number(group[1]) + 1)) if group[1] else [
            ordinal_number(group[2] or "1"), ordinal_number(group[3] or "1")]
    elif chart.get("pendingGroup") and text in ("", "那", "就", "看", "改成", "那就") and (
            DAY_TOKEN.search(query) or SLOTS.search(query)):
        ranks, metric, count = chart["pendingGroup"]
    else:
        return None
    titles = [chart.get("ranks", {}).get(str(rank), []) for rank in ranks]
    if len(set(ranks)) != len(ranks) or any(len(grouped) != 1 for grouped in titles):
        return outcome("clarify", "名次重复、缺失或有并列，请按榜上显示的菜名逐一查询。", keep)
    scope = apply_scope(query, chart.get("liveScope", {}), ctx)
    if not scope or scope.get("date", "") < local_today(ctx).isoformat():
        keep["mealPopularity"]["pendingGroup"] = [ranks, metric, count]
        return outcome("clarify", "榜单是历史数据。想查哪一天的菜单？可以说「今天」或「明天午餐」。", keep)
    detail = {"available": "有卖", "quantities": "还剩几份", "stock": "还剩几份"}.get(metric, "多少钱")
    return {"plan": Plan(intent="offers"), "compare": Comparison(metric, count, titles=tuple(t[0] for t in titles)),
            "rank_reference": {**keep["mealPopularity"], "liveScope": scope, "detail": detail}}


def _rank_reference(query, chart, memory, ctx):
    """名次来自上次实际展示的榜单，价格和余量只从重新查询的可订菜单取得。"""
    keep = {k: v for k, v in memory.items() if k == "draftId"}
    keep["mealPopularity"] = {k: v for k, v in chart.items() if k not in ("liveScope", "detail", "pendingGroup")}
    if grouped := _rank_group(query, chart, keep, ctx):
        return grouped
    item = RANK_ITEM.search(query)
    live = chart.get("liveScope")
    if item:
        number = (item[1] or "1").translate(str.maketrans("一二三四五", "12345"))
        rest = query[:item.start()] + query[item.end():]
    else:
        number, rest = chart.get("focus", "1"), query
    rest = SLOTS.sub("", DAY_TOKEN.sub("", rest))
    rest = re.sub(r"^(?:那|请问|现在|这个|这道菜|它|的|也|再看|换成|改成|呢,|,)+", "", rest).strip("呢吗啊呀吧?!。,")
    lookup = RANK_LOOKUP.fullmatch(rest) or (item and RANK_ORDER.fullmatch(rest))
    sales = RANK_SALES.fullmatch(rest)
    named = item and rest in ("是什么", "是啥", "是哪道菜", "叫什么", "叫什么名字", "是什么菜")
    # 单说“那晚餐呢”在榜单上改统计餐次，在询价后改查同一道菜的供餐餐次。
    change_scope = live is not None and (DAY_TOKEN.search(query) or SLOTS.search(query))
    if not (lookup or sales or named or (not rest and (item or change_scope))):
        return None
    titles = chart.get("ranks", {}).get(number, [])
    if not titles and number == "1" and chart.get("leader"):
        titles = [chart["leader"]]
    if not titles:
        return outcome("clarify", f"刚才的榜单没有第 {number} 名。想看榜上的哪道菜？", keep)
    keep["mealPopularity"]["focus"] = number
    label = f"第 {number} 名是" + "、".join(titles)
    if sales:
        return outcome("text", f"刚才的榜单{label}。" + PORTION_GUIDE, keep)
    if len(titles) > 1:
        return outcome("clarify", f"并列{label}。想查哪一道？请告诉我菜名。", keep)
    if named or (not lookup and live is None):
        return outcome("text", f"刚才的榜单{label}。可以继续问「今天还能订吗」。", keep)
    if re.search(r"[昨今明]早", query):
        return outcome("clarify", "目前只能查看午餐和晚餐。想查哪一餐？", keep)
    scope = apply_scope(query, live or {}, ctx)
    if scope is None or scope.get("date", local_today(ctx).isoformat()) < local_today(ctx).isoformat():
        return outcome("clarify", "过去的预订榜不能说明当前库存。要查今天还是明天的可订菜单？", keep)
    detail = rest if lookup else chart.get("detail", "可订")
    return {"plan": Plan(intent="offers"), "ranked_title": titles[0], "memory": memory,
            "rank_reference": {**keep["mealPopularity"], "liveScope": scope, "detail": detail}}


# “大家最近都在点什么”要统计一段时间的预订。先在这里确定问题范围，后面 popularity_turn 才查工具。
def popularity_route(text, previous, memory, ctx, *, ranked_menu=None):
    query = re.sub(r"\s+", "", normalize("NFKC", text)).lower()
    query = re.sub(r"((?:最)?近|过去)([一二两三0-9]+)个(月|星期|礼拜)", r"\1\2\3", query)
    today = local_today(ctx)
    original = _rank_dates(SAME_FILTERS.sub("", query) if previous else query, today)
    # 同时保留原句和去掉否定条件的句子。例如“不要午餐，换成晚餐”只应统计晚餐。
    query = positive_scope(original)
    ranking = TREND.search(query)
    if (ranking or previous or ranked_menu) and PRIVATE_RANK.search(query):
        return {"plan": Plan(intent="decline")}
    if OTHER.search(query):
        return None
    if RECENT_MENU.fullmatch(query):
        return {"plan": Plan(intent="offers")}
    if previous or ranked_menu:
        reference = _rank_reference(query, previous or ranked_menu, memory, ctx)
        if reference:
            return reference
    if previous and CHANGE_DAY.fullmatch(query):
        return outcome("clarify", "想看哪一天的销量榜？可以说「昨天」或「前天」。",
                       {**memory, "mealPopularity": previous})
    shift = DAY_SHIFT.search(query)
    query = DAY_SHIFT.sub("", query)
    all_slots = ALL_SLOTS.search(query)
    slot = None if all_slots else meal_slot(query)
    period = SPAN.search(query) or DAY_TOKEN.search(query)
    date_range = DAY_RANGE.search(query)
    daily = re.search(r"每一?[日天]|日榜|(?<![昨前])日销量", query)
    short = SLOTS.sub("", DAY_TOKEN.sub("", SPAN.sub("", ALL_SLOTS.sub("", DAY_RANGE.sub("", query)))))
    short = short.replace("日销量", "销量")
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
    follow = previous and (all_slots or SLOTS.search(original) or slot or period or shift) and FOLLOW.fullmatch(short)
    # A generic "which one is popular?" requires an immediately preceding menu or ranking.
    contextual = (previous or memory.get("candidateIds") or "menuScope" in memory) and SHORT_RANK.fullmatch(
        TREND.sub("", short))
    # “销量榜”在本小区可独立查询。“手机销量榜”“昨天什么卖得好”没有指明餐食，不能猜。
    standalone = RANK_SIGNAL.search(short) and not CHART_WORDS.sub("", RANK_SIGNAL.sub("", short))
    shared = NEIGHBORS.search(query) and COMMON_CHOICE.search(query)
    if not (follow or (ranking and (food or contextual or standalone)) or
            (shared and (food or re.search(r"(?:点|下单|订)(?:的|了)?(?:啥|什么)", query)))):
        return None
    if BOTTOM.search(query):
        return outcome("clarify", "只能查询有效预订份数靠前的餐食，暂时无法按销量从低到高查询。", keep)
    # A resident may repeat the full predicate when changing the slot, e.g.
    # “那午餐哪道菜卖得好？” Keep the prior range only for an explicit continuation.
    # 检查用户是否在修改同一份榜单。比如从“近三天”改到“那晚餐呢”，应当保留这三天。
    keep_filters = SAME_FILTERS.search(text) or re.match(rf"那|{REPLACEMENT}|再看|只看|就看", query)
    inherit = previous and (follow or contextual or shift or keep_filters)
    # 点名查某天的完整榜单相当于重新打开日榜。“那今天呢”或明确沿用条件时才延续餐次。
    new_chart = (daily or (period and re.search(r"销量榜|销售榜|热销榜|销量排行", query)))
    if new_chart and not shift and not keep_filters:
        inherit = contextual = False
    if not all_slots and not slot and SLOTS.search(original):
        return outcome("clarify", "想看午餐还是晚餐的热度？也可以说「餐次不限」。", keep)
    if EXTRA_MEAL.search(query):
        return outcome("clarify", "目前可按午餐或晚餐统计预订热度，想看看哪一餐？", keep)
    menu = memory.get("menuScope", {}) if contextual else {}
    if re.search(r"下周|下个?月|明年", query):
        return outcome("clarify", "只能查询截至今天的预订，想看哪一天？", keep)
    day = service_date(query, ctx)
    if shift:
        window = shifted_window(previous, shift, today)
        if not window or period:
            prior = {**keep, "mealPopularity": previous} if previous else keep
            return outcome("clarify", "要看哪一天的销量榜？请指定今天或更早的日期。", prior)
        start, end = window
    elif date_range and len(DAY_TOKEN.findall(query)) == 2:
        days = [service_date(token, ctx) for token in date_range.groups()]
        if "invalid" in days or days[0] > days[1]:
            return outcome("clarify", "请按先后顺序指定有效日期，例如「前天到昨天」。", keep)
        start, end = map(date.fromisoformat, days)
    elif day == "invalid":
        return outcome("clarify", "想查哪天的热门餐食？可以说「昨天」或「近七天」。", keep)
    # 明确某一天优先，其次解析时间段，再考虑沿用上轮范围。都没有时默认含今天的近七天。
    elif day:
        start = end = date.fromisoformat(day)
    elif period:
        start, end = post_window(query, today)
    elif daily:
        start = end = today
    elif inherit:
        start, end = date.fromisoformat(previous["start"]), date.fromisoformat(previous["end"])
    elif menu.get("date"):
        start = end = date.fromisoformat(menu["date"])
    else:
        start, end = today - timedelta(days=6), today
    # 起止日都计入，日期相减得到 30 就覆盖 31 天。超过范围或包含未来日期时先询问用户。
    if end > today or (end - start).days >= 31:
        return outcome("clarify", "只能统计截至今天、最多 31 天的预订。要看近七天的热门餐食吗？", keep)
    if not all_slots and not slot:
        slot = previous["slot"] if inherit else menu.get("slot")
    scope = {"start": start.isoformat(), "end": end.isoformat(), "slot": slot}
    if daily and start != end:
        return outcome("clarify", "一次只能查一天的日榜，想先看哪一天？", {**keep, "mealPopularity": scope})
    return {"popularity": scope, "memory": keep}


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
        ranks = memory["mealPopularity"]["ranks"] = {}
        # groupby 把相邻的同名次记录归在一起。并列第一时不能替用户任选一道当作下轮的“第一名”。
        for rank, group in groupby(rows, key=lambda row: row["rank"]):
            titles = [row["title"] for row in group]
            ranks[str(rank)] = titles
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
