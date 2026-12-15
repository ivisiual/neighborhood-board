"""Resolve date, meal-slot and list references in a resident's menu conversation."""
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from planner import MENU_ORDINAL, meal_slot


DAY_WORDS = {
    "前天": -2, "昨天": -1, "昨日": -1, "昨晚": -1, "今天": 0, "今日": 0, "今晚": 0, "今早": 0,
    "明天": 1, "明日": 1, "明晚": 1, "明早": 1, "后天": 2, "大后天": 3,
}
CALENDAR_DAY = r"(?<![0-9])(?:[0-9]{4}\s*年\s*)?[0-9]{1,2}\s*月\s*[0-9]{1,2}\s*[日号]"
DAY_TOKEN = re.compile(CALENDAR_DAY + "|" + r"(?<![0-9])[0-9]{4}-[0-9]{2}-[0-9]{2}(?![0-9])|" +
                       "|".join(sorted(DAY_WORDS, key=len, reverse=True)))
SLOTS = re.compile(r"午餐|午饭|中午|晚餐|晚饭|晚上")
_ANY = r"(?:不限|都(?:可以|行|可)|随便|无所谓)"
ANY_DAY = re.compile(rf"(?:日期|日子|哪天){_ANY}|不(?:限|挑)(?:制)?日期")
ANY_SLOT = re.compile(rf"(?:午(?:餐|饭)?(?:和|或|、)?晚(?:餐|饭)|午晚餐|餐(?:次|别)|哪(?:一)?餐){_ANY}|不(?:限|挑)(?:制)?餐(?:次|别)")
NEGATED = re.compile(rf"(?:不是|不看|不要)(?:{DAY_TOKEN.pattern}|{SLOTS.pattern})")
# In an explicit correction the resident names the old value before its replacement.
REPLACEMENT = r"(?:改成|改为|换成|换到|换为)"
OLD_DAY = re.compile(rf"(?:{DAY_TOKEN.pattern})(?={REPLACEMENT}(?:{DAY_TOKEN.pattern}))")
OLD_SLOT = re.compile(rf"(?:{SLOTS.pattern})(?={REPLACEMENT}(?:{SLOTS.pattern}))")
SCOPE_FILLER = re.compile(
    r"(?:[，,。!！?？、\s]|那|还是|说错了|我说错了|是|而是|不对|其实|改成|改为|改回|换成|换到|换回|"
    r"同样(?:的)?条件|其他(?:条件)?不变|看看|的话|只看|换|改|有啥|有什么|有哪些|推荐|的|吧|呢|呀)*"
)
MORE = re.compile(
    r"(?:那|请|再)?(?:还(?:有(?:没有|什么|啥)?|能看看)(?:点)?(?:别的|其他的?|其它的?)(?:菜|餐食|选择)?"
    r"|(?:真(?:的)?|就)?没(?:有)?(?:别的|其[他它]的?|更多的?)(?:饭|菜|餐食|选择|口味)?"
    r"|(?:就|只[有剩])这(?:些|几[道种样])(?:饭|菜)?|还有什么(?:菜)?|换(?:一)?(?:道|种|批)|下(?:一)?(?:页|批)|再(?:看看|来)(?:一批|其他的|别的))"
    r"(?:吗|呢|吧|呀|了|[？?。！!\s])*"
)
_DETAIL_WORD = r"多少钱|什么价(?:格)?|啥价|单价|价格|价钱|几块钱?|还剩|还有(?:多少|几份)|余量|库存"
DETAIL_WORD = re.compile(_DETAIL_WORD)
DETAIL_FILLER = re.compile(
    r"(?:[，,。!！?？、\s]|我|只想|先|问问|问|想|知道|刚才|刚刚|列表里|推荐的|请问|看看|看|排在|排第|排|一下|那|这|它|菜|餐|道|个|份|的|"
    r"现在|一份|每份|是|还|卖|要|有多少|有|多少|几份|呢|呀)*"
)


def menu_detail(text, memory):
    if not DETAIL_WORD.search(text):
        return False
    # Only prices/stock for a visible title, an ordinal, or a short reference.
    # An unrelated product with a price question must not inherit the menu.
    leftover = MENU_ORDINAL.sub("", text)
    for title in memory.get("menuTitles", ()):
        leftover = leftover.replace(title, "")
    return DETAIL_FILLER.fullmatch(DETAIL_WORD.sub("", leftover)) is not None


def local_today(ctx):
    clock = getattr(ctx, "today", None)
    return clock() if callable(clock) else datetime.now(ZoneInfo("Asia/Shanghai")).date()


def service_date(text, ctx):
    tokens = DAY_TOKEN.findall(text)
    if not tokens:
        return None
    today = local_today(ctx)

    def resolve(token):
        if token in DAY_WORDS:
            return today + timedelta(days=DAY_WORDS[token])
        if "月" in token:
            fields = [int(part) for part in re.findall(r"[0-9]+", token)]
            # A month and day without an explicit year refer to this Shanghai calendar year.
            return date(*(fields if len(fields) == 3 else [today.year, *fields]))
        return date.fromisoformat(token)

    try:
        days = {resolve(token) for token in tokens}
    except (ValueError, OverflowError):
        return "invalid"
    if len(days) != 1:
        return "invalid"
    return days.pop().isoformat()


def menu_scope_followup(text):
    if not (DAY_TOKEN.search(text) or SLOTS.search(text) or ANY_SLOT.search(text) or ANY_DAY.search(text)):
        return False
    for pattern in (NEGATED, ANY_SLOT, ANY_DAY, DAY_TOKEN, SLOTS):
        text = pattern.sub("", text)
    return SCOPE_FILLER.fullmatch(text) is not None


def apply_scope(text, previous, ctx):
    """Return the revised scope; None means the resident needs to choose a day or slot."""
    scope = dict(previous)
    positive = OLD_SLOT.sub("", OLD_DAY.sub("", NEGATED.sub("", text)))
    day = service_date(positive, ctx)
    slot = meal_slot(positive)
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
    elif SLOTS.search(text):
        return None
    return scope
