"""Resolve date, meal-slot and list references in a resident's menu conversation."""
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from menu_filters import is_filter_followup
from planner import MENU_ORDINAL, QUANTITY, meal_slot


DAY_WORDS = {
    "前天": -2, "昨天": -1, "昨日": -1, "昨晚": -1, "今天": 0, "今日": 0, "今晚": 0, "今早": 0,
    "昨早": -1, "明天": 1, "明日": 1, "明晚": 1, "明早": 1, "明儿": 1, "后天": 2, "大后天": 3,
}
CALENDAR_DAY = r"(?<![0-9])(?:[0-9]{4}\s*年\s*)?[0-9]{1,2}\s*月\s*[0-9]{1,2}\s*[日号]"
DAY_TOKEN = re.compile(CALENDAR_DAY + "|" + r"(?<![0-9])[0-9]{4}-[0-9]{2}-[0-9]{2}(?![0-9])|" +
                       "|".join(sorted(DAY_WORDS, key=len, reverse=True)))
SLOTS = re.compile(r"午餐|午饭|中午|晚餐|晚饭|晚上")
# These are conversational periods only. The menu API accepts lunch and dinner.
EXTRA_MEAL = re.compile(
    r"(?P<brunch>早午餐)|(?P<breakfast>早餐|早饭|早点(?=儿?(?:吗|呢|有|吃|的|[？?。！!]|$)))"
    r"|(?P<tea>下午茶)|(?P<late>夜宵|宵夜)"
)
MORNING = re.compile(r"[今明昨]早(?:上|晨)?|早上|早晨|清早|上午|一大早")
CLOCK = re.compile(r"(?:[0-9一二三四五六七八九十两]{1,3}点半?|[0-9]{1,2}[:：][0-9]{2})(?:左右)?")
PERIOD_LABELS = {"breakfast": "早餐", "brunch": "早午餐", "tea": "下午茶", "late": "夜宵"}
_ANY = r"(?:不限|都(?:可以|行|可)|随便|无所谓)"
ANY_DAY = re.compile(rf"(?:日期|日子|哪天){_ANY}|不(?:限|挑)(?:制)?日期")
_PAIR = r"(?:(?:午[餐饭]?|中午)[和跟、]?(?:晚[餐饭]|晚上)|(?:晚[餐饭]|晚上)[和跟、]?(?:午[餐饭]|中午))"
ANY_SLOT = re.compile(
    rf"{_PAIR}(?:{_ANY}|都(?:看看?|查查?|要)|(?=呢|[?？。！!]|$))"
    rf"|(?:午[餐饭]?或晚[餐饭]|餐[次别]|哪一?餐){_ANY}|不(?:限|挑)(?:制)?餐[次别]"
)
NEGATED = re.compile(
    rf"(?:不是|不看|不要看?|不用看?|不想看)(?:{DAY_TOKEN.pattern}|{SLOTS.pattern})了?"
    rf"|(?:{SLOTS.pattern})先?(?:不用看?|不看|不要|不需要|不想看)了?(?=[，,。!！?？\s]|换|改|$)"
)
# In an explicit correction the resident names the old value before its replacement.
REPLACEMENT = r"(?:改成|改为|改到|改回|换成|换到|换回|换为)"
OLD_DAY = re.compile(rf"(?:{DAY_TOKEN.pattern})(?={REPLACEMENT}(?:{DAY_TOKEN.pattern}))")
OLD_SLOT = re.compile(rf"(?:{SLOTS.pattern})(?={REPLACEMENT}(?:{SLOTS.pattern}))")
SCOPE_FILLER = re.compile(
    rf"(?:[，,。!！?？、\s]|那|还是|说错了|我说错了|是|而是|不对|其实|{REPLACEMENT}|"
    r"同样(?:的)?条件|其他(?:条件)?不变|帮我|看看|看一下|查一下|只看|看|的话|换|改|有啥|有什么|有哪些|推荐|的|吧|呢|呀|啊|就|可以)*+"
)
MEAL_QUESTION = re.compile(
    r"(?:还?(?:有啥|有什么|有哪些|有没有|有吗)(?:好吃的|吃的|可订的|饭|菜|餐食)?|吃(?:点)?(?:什么|啥)|"
    r"(?:还)?(?:能|可以|可)订(?:什么|啥)|菜单)(?:呢|呀|啊|[。？！?!\s])*+$"
)
MORE = re.compile(
    r"(?:(?:那|请问)?还(?:有(?:没有|没|吗|么)|有更多(?:的)?吗)[呢嘛呀？?。！!\s]*|"
    r"(?:那|请|再)?(?:还(?:有(?:没有|什么|啥)?|能看看)(?:点)?(?:别的|其他的?|其它的?)(?:菜|餐食|选择)?"
    r"|(?:真(?:的)?|就)?没(?:有)?(?:别的|其[他它]的?|更多的?)(?:饭|菜|餐食|选择|口味)?"
    r"|(?:就|只[有剩])这(?:些|几[道种样])(?:饭|菜)?|还有什么(?:菜)?|换(?:一)?(?:道|种|批)|下(?:一)?(?:页|批)|再(?:看看|来)(?:一批|其他的|别的))"
    r"(?:吗|呢|吧|呀|了|[？?。！!\s])*)"
)
PORTION_PRICE = r"(?:[一二两三四五六七八九十0-9]+\s*[份碗]\s*)?(?:一共|合计|总共|加起来)?多少钱"
_DETAIL_WORD = rf"{PORTION_PRICE}|什么价(?:格)?|啥价|单价|价格|价钱|几块钱?|还剩|剩(?:几|多少)份|还有(?:多少|几份)|余量|库存"
DETAIL_WORD = re.compile(_DETAIL_WORD)
DETAIL_FILLER = re.compile(
    r"(?:[，,。!！?？、\s]|我|只想|先|问问|问|想|知道|刚才|刚刚|列表里|推荐的|请问|看看|看|排在|排第|排|一下|那|这|它|菜|餐|道|个|份|的|"
    r"现在|一份|每份|是|还|卖|要|有多少|有|多少|几份|呢|呀)*"
)


def menu_candidates(rows):
    """Snapshot only the displayed page, in display order. Stock and prices must be read live."""
    # 菜名和编号一一对应。同名菜可能属于不同日期或餐次，不能只记整个查询的筛选条件。
    return {
        "candidateIds": [row["offerId"] for row in rows],
        "menuTitles": [row["title"] for row in rows],
        "menuSchedule": {row["offerId"]: {"date": row["serviceDate"], "slots": list(row["slots"])}
                         for row in rows},
    }


def menu_detail(text, memory):
    if not DETAIL_WORD.search(text):
        return False
    # Only prices/stock for a visible title, an ordinal, or a short reference.
    # An unrelated product with a price question must not inherit the menu.
    leftover = MENU_ORDINAL.sub("", text)
    for title in memory.get("menuTitles", ()):
        leftover = leftover.replace(title, "")
    return DETAIL_FILLER.fullmatch(DETAIL_WORD.sub("", leftover)) is not None


# 正式请求按上海日历算今天。测试可以给 ctx 提供一个 today 函数，让相对日期每次都得到相同结果。
def local_today(ctx):
    clock = getattr(ctx, "today", None)
    return clock() if callable(clock) else datetime.now(ZoneInfo("Asia/Shanghai")).date()


# 留意三类返回值。没说日期给 None，明确但无法确定某一天给 "invalid"，有效日期给年-月-日字符串。
def service_date(text, ctx):
    tokens = DAY_TOKEN.findall(text)
    if not tokens:
        return None
    today = local_today(ctx)

    def resolve(token):
        # 比如“明天”是今天加一天。timedelta 负责处理跨月、跨年，不需要手写月份天数。
        if token in DAY_WORDS:
            return today + timedelta(days=DAY_WORDS[token])
        if "月" in token:
            fields = [int(part) for part in re.findall(r"[0-9]+", token)]
            # A month and day without an explicit year refer to this Shanghai calendar year.
            return date(*(fields if len(fields) == 3 else [today.year, *fields]))
        return date.fromisoformat(token)

    try:
        # 集合会合并指向同一天的不同说法。若最后还有两天，调用方就要追问具体选哪天。
        days = {resolve(token) for token in tokens}
    except (ValueError, OverflowError):
        return "invalid"
    if len(days) != 1:
        return "invalid"
    return days.pop().isoformat()


# 判断“那明晚呢”能否接着之前的菜单聊。把日期、餐次等去掉，再看剩余文字是否只是衔接语。
def menu_scope_followup(text):
    if not (DAY_TOKEN.search(text) or SLOTS.search(text) or ANY_SLOT.search(text) or ANY_DAY.search(text)):
        return False
    # 居民否定前一批菜后仍可切换供餐日，余下内容必须是纯日期、餐次或问菜单。
    text = re.sub(r"^(?:这些|这几道菜?)?都?不(?:想吃|喜欢|合适)(?:了)?[，,。]\s*", "", text)
    # A named slot without a new date can still have a full question attached.
    if SLOTS.search(text) and not DAY_TOKEN.search(text):
        text = MEAL_QUESTION.sub("", text)
        text = re.sub(rf"(?:不是|不要|不看)?(?:{EXTRA_MEAL.pattern})(?=改成|换成|[，,]?是)", "", text)
    for pattern in (NEGATED, ANY_SLOT, ANY_DAY, DAY_TOKEN, SLOTS):
        text = pattern.sub("", text)
    return SCOPE_FILLER.fullmatch(text) is not None


# 这里检查键是否存在。上一轮即使筛出零道菜，仍可以继续改预算或日期。
def has_menu_context(memory):
    return any(key in memory for key in ("candidateIds", "menuScope", "menuFilters", "booking"))


def extra_period(text, *, browsing, pending=None):
    """Resolve a named meal or a short time edit, never a time attached to an explicit lunch/dinner."""
    # 先排除被否定的餐段，避免把“不要早餐，改午餐”识别成还要早餐。
    positive = NEGATED.sub("", text)
    meal = EXTRA_MEAL.search(positive)
    if meal:
        # In “今晚有夜宵吗”, 今晚 provides the date, not a request for dinner.
        if re.search(r"午[餐饭]|晚[餐饭]", EXTRA_MEAL.sub("", positive)):
            return None
        return meal.lastgroup
    if meal_slot(positive) or ANY_SLOT.search(text):
        return None
    if browsing and "下午" in positive and SCOPE_FILLER.fullmatch(
            MEAL_QUESTION.sub("", DAY_TOKEN.sub("", positive.replace("下午", "")))):
        return "afternoon"
    # 单说“早上”需要前文。“明天早上呢”接在菜单后可以指早餐，换个话题就不能直接这样猜。
    if MORNING.search(positive):
        remainder = CLOCK.sub("", DAY_TOKEN.sub("", MORNING.sub("", positive)))
        if browsing and (SCOPE_FILLER.fullmatch(MEAL_QUESTION.sub("", remainder))
                         or is_filter_followup(remainder)):
            return "breakfast"
        if QUANTITY.search(remainder) or re.search(
                r"吃|菜单|餐食|套餐|饭|菜|粥|包子|豆浆|油条|面包|馒头|饺子|几份|[订定]餐|能订(?:啥|什么)", remainder):
            return "breakfast"
    # 用户只改日期或条件时，可以沿用上一次还在讨论的餐段，再由 meal_skill 决定给什么建议。
    if pending and (menu_scope_followup(text) or is_filter_followup(text)):
        return pending
    return None


def positive_scope(text):
    """Remove rejected slots and the old side of explicit date or slot changes."""
    return OLD_SLOT.sub("", OLD_DAY.sub("", NEGATED.sub("", text)))


def apply_scope(text, previous, ctx):
    """Return the revised scope; None means the resident needs to choose a day or slot."""
    # 复制旧范围后分别更新日期和餐次。比如之前是明天午餐，“换晚餐”只改 slot，日期仍是明天。
    scope = dict(previous)
    positive = positive_scope(text)
    day = service_date(positive, ctx)
    slot = meal_slot(positive)
    # pop(key, None) 在键不存在时也能安全执行。主动说日期不限与没有提到日期要分别处理。
    if ANY_DAY.search(text):
        scope.pop("date", None)
    elif day == "invalid" or (not day and DAY_TOKEN.search(text)):
        return None
    elif day:
        scope["date"] = day
    if ANY_SLOT.search(text):
        scope.pop("slot", None)
    elif slot:
        scope["slot"] = slot
    # 看见餐次字样但没解析出唯一选择，返回 None 让上层追问。空字典则代表没有限定范围。
    elif SLOTS.search(text):
        return None
    return scope
