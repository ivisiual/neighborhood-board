"""Filters for resident menu browsing. Prices are integer fen on each published offer."""

from dataclasses import dataclass
from decimal import Decimal
import re
import unicodedata


_DIGITS = dict(zip("零一二三四五六七八九", range(10)))
_DIGITS.update({"〇": 0, "两": 2})
_DIGIT = r"[0-9零〇一二两三四五六七八九]"
_ZH = "零〇一二两三四五六七八九十百千"
_NUMBER = rf"(?:[0-9]+(?:\.[0-9]{{1,2}})?|[{_ZH}]+(?:点{_DIGIT}{{1,2}})?)"
# Colloquial amounts include 十五块五, 12元5角 and 12元05分.
_AMOUNT = rf"{_NUMBER}(?:(?:块钱|块|元|圆)(?:{_DIGIT}{{1,2}}分|{_DIGIT}[角毛](?:{_DIGIT}分)?|{_DIGIT})?)?"
_LEFT = rf"(?<![0-9.{_ZH}])(?<![{_ZH}0-9]点)"
_RIGHT = rf"(?![0-9.{_ZH}点])"
_RANGE = re.compile(rf"{_LEFT}(?P<low>{_AMOUNT})(?:到|至|[-~～—–])(?P<high>{_AMOUNT}){_RIGHT}")
# Without a price subject these adjustments need a currency marker. “放宽到十八份”
# changes a count, whereas “放宽到十八块” updates the previous menu price ceiling.
_IMPLICIT_CEILING = ("放宽到", "放宽至", "提高到", "上调到", "调高到", "降低到", "调低到", "下调到", "降到", "提到")
_CUES = {
    "max": ("不要超过", "不要高于", "不能超过", "不能高于", "别超过", "别高于", "不超过", "不高于", "不多于", "至多", "最多", "最高", "上限", "预算", "<=", *_IMPLICIT_CEILING),
    "less": ("便宜于", "低于", "小于", "少于", "不到", "<"),
    "min": ("别低于", "不要低于", "不少于", "不低于", "不小于", "至少", "最低", "起步价", "下限", ">="),
    "more": ("超过", "高于", "多于", "大于", "贵于", ">"),
}
_SUFFIXES = {"max": ("以下", "以内", "之内", "内", "封顶"), "min": ("以上", "起步", "起")}
_CURRENCY = re.compile("[元圆块]")
_OTHER_UNITS = re.compile(r"(?:个|份|人|天|日|号|周|岁|分(?:钟)?|秒|小时|月|年|件|克|公斤|米|公里|折|%|点)")
_PRICE_CONTEXT = re.compile(r"(?:预算|价位|价格|单价|每份|人均|块钱|元)(?:是|为|在|从)?$")


def _alternatives(groups):
    words = sorted((word for words in groups.values() for word in words), key=len, reverse=True)
    return "|".join(re.escape(word) for word in words)


_PREFIX = re.compile(rf"(?P<op>{_alternatives(_CUES)})(?:整体改成|整体改为|重新改成|重新改为|换成|换为|调整为|改成|改为|改到|提高到|上调到|调高到|提到|放宽到|放宽至|调到|调整到|降低到|调低到|下调到|降到|为|是|在)?(?P<price>{_AMOUNT}){_RIGHT}")
_SUFFIX = re.compile(rf"{_LEFT}(?P<price>{_AMOUNT})(?P<op>{_alternatives(_SUFFIXES)})")
_OPERATORS = {word: key for table in (_CUES, _SUFFIXES) for key, words in table.items() for word in words}


def _digit(char):
    return int(char) if char.isascii() else _DIGITS[char]


def _whole(chinese):
    if not any(c in "十百千" for c in chinese):
        return int("".join(str(_digit(c)) for c in chinese))
    total, current = 0, None
    for char in chinese:
        if char in "十百千":
            total += (1 if current is None else current) * {"十": 10, "百": 100, "千": 1000}[char]
            current = None
        else:
            current = _digit(char)
    return total + (current or 0)


# 预算先统一成“分”再比较。15.5 元和十五块五都应按 1550 分处理。
def _fen(amount):
    number, _, minor = re.fullmatch(rf"({_NUMBER})(块钱|块|元|圆)?(.*)", amount).groups()
    if number[0].isascii():
        # 从十进制字符串直接构造 Decimal，再乘 100，避免先转二进制浮点数带来的误差。
        fen = int(Decimal(number) * 100)
    else:
        integer, _, fraction = number.partition("点")
        fen = _whole(integer) * 100 + int("".join(str(_digit(c)) for c in fraction).ljust(2, "0"))
    if not minor:
        return fen
    if "毛" in minor or "角" in minor:
        return fen + _digit(minor[0]) * 10 + (_digit(minor[2]) if len(minor) == 4 else 0)
    if minor.endswith("分"):
        return fen + _whole(minor[:-1])
    return fen + _digit(minor) * 10


_VEGAN = re.compile(r"纯素|全素|严格素食|不吃(?:任何)?动物(?:制品|食材)|\bvegan\b", re.I)
# Excluding one named meat (牛肉, 肉丝, etc.) does not imply a vegetarian diet.
_MEAT = r"(?:荤(?:菜|腥)?|肉(?:类)?(?:制品)?(?!末|沫|片|丝|馅|丸|丁|松|酱|肠|汤|骨|饼))"
_VEGETARIAN = re.compile(
    r"素菜|素食|吃素(?:菜|食|的|餐)?|素的|素餐|素一点|素一些|素[面饭]"
    rf"|无{_MEAT}"
    rf"|(?:不吃|不要|不想吃|不能吃|别放|不放|不加|不带|不含)(?:加|放|含|带)?(?:任何|一点)?{_MEAT}"
)
_DENIED_DIET = re.compile(r"(?:不想|不爱|不喜欢|不要|不需要|不打算|不是|不|别)(?:吃|要)?$")
# A positive ingredient or label is necessary. Familiar but ambiguous names
# such as 扬州炒饭、麻婆豆腐 and 三鲜饺子 do not establish the ingredients.
_PLANT = r"时蔬|蔬菜|青菜|小白菜|白菜|菠菜|西兰花|生菜|油麦菜|油菜|菜心|西芹|芹菜|韭菜|香菇|双菇|菌菇|杏鲍菇|金针菇|木耳|豆腐|香干|豆干|腐竹|豆角|毛豆|鹰嘴豆|百合|山药|莲藕|土豆|茄子|番茄|西红柿|黄瓜|冬瓜|丝瓜|南瓜|萝卜|彩椒|青椒|玉米|地三鲜"
_DISH_PART = r"清炒|素炒|凉拌|蒜蓉|手撕|清蒸|白灼|家常|干煸|炝炒|清煮|咖喱|杂粮|荞麦|糙米|小米|盖浇|盖|烩|炒|蒸|烧|焖|拌|煮|煲|饭|面|水饺|饺子|套餐|拼盘|粉丝|汤|粉|配|和"
_PLANT_DISH = re.compile(rf"(?:{_PLANT}|{_DISH_PART})+")
_HAS_PLANT = re.compile(_PLANT)
_VEG_LABEL = re.compile(r"纯素|全素|素食|素菜|素炒|素什锦|素三鲜|素馅|素斋|斋饭|蛋奶素")
_ANIMAL = re.compile(r"肉|荤|猪|鸡|鸭|鹅|牛|羊|鱼|虾|蟹|蚝|蛤|贝|鱿|鲍|鳗|鳝|排骨|骨汤|高汤|火腿|培根|香肠|腊肠|午餐肉|海鲜|瑶柱|明胶")
_EGG_DAIRY = re.compile(r"蛋|奶|乳|黄油|芝士|奶酪|蜂蜜")


# 判断依据只有菜名。“杏鲍菇”不能因为有“鲍”字就判作海鲜。这种筛选无法保证配料或烹饪方式。
def _matches_diet(title, diet):
    # 鸡蛋 is not chicken meat, and 杏鲍菇 is a mushroom.
    ingredients = title.replace("杏鲍菇", "菌菇").replace("鸡蛋", "蛋")
    if _ANIMAL.search(ingredients) or re.search(r"(?:非|不是)(?:纯|全)?素", title):
        return False
    if diet == "vegan":
        return bool(_VEGAN.search(title)) and not _EGG_DAIRY.search(ingredients)
    return bool(_VEG_LABEL.search(title) or (_HAS_PLANT.search(title) and _PLANT_DISH.fullmatch(title)))


# MenuFilters 表示已经生效的范围。frozen=True 让改条件时返回新对象，旧状态仍可用于对照。
@dataclass(frozen=True)
class MenuFilters:
    """Bounds are inclusive, including when the resident used a strict inequality."""
    min_fen: int | None = None
    max_fen: int | None = None
    diet: str | None = None

    @property
    def active(self):
        return self.min_fen is not None or self.max_fen is not None or self.diet is not None

    def updated(self, new):
        if new.min_fen is None and new.max_fen is None:
            return MenuFilters(self.min_fen, self.max_fen, new.diet or self.diet)
        return MenuFilters(new.min_fen, new.max_fen, new.diet or self.diet)

    # 比较的是每份单价 unitPriceFen。预算明确时，缺价、负数或类型错误的菜都不能说符合条件。
    def matches(self, offer):
        if self.min_fen is not None or self.max_fen is not None:
            price = offer.get("unitPriceFen")
            if type(price) is not int or price < 0:
                return False
            if self.min_fen is not None and price < self.min_fen:
                return False
            if self.max_fen is not None and price > self.max_fen:
                return False
        # 价格过关后再判断饮食。用户同时要求便宜和素食时，两项都必须满足。
        return self.diet is None or _matches_diet(offer.get("title") or "", self.diet)

    def describe(self):
        def yuan(fen):
            return format(Decimal(fen).scaleb(-2), "f").rstrip("0").rstrip(".")
        labels = []
        if self.min_fen is not None and self.max_fen is not None:
            labels.append(f"{yuan(self.min_fen)}至{yuan(self.max_fen)}元")
        elif self.max_fen is not None:
            labels.append(f"不超过{yuan(self.max_fen)}元")
        elif self.min_fen is not None:
            labels.append(f"至少{yuan(self.min_fen)}元")
        if self.diet:
            labels.append("纯素" if self.diet == "vegan" else "素菜")
        return "、".join(labels)


# MenuUpdate 表示这一句话改变了什么。只看 values 会分不清“没有说预算”和“取消预算”。
@dataclass(frozen=True)
class MenuUpdate:
    """A resident can keep, change or explicitly remove each preference.

    MenuFilters holds the effective values. This patch records what the resident
    actually said so that an omitted limit is distinguishable from a cleared one.
    """
    values: MenuFilters
    clear_price: bool = False
    clear_diet: bool = False
    keep: bool = False
    # 只跳过本轮的长期口味。它不属于 MenuFilters，不写入会话的下一轮。
    pause_preferences: bool = False

    @property
    def active(self):
        return self.values.active or self.clear_price or self.clear_diet or self.keep or self.pause_preferences

    def apply(self, previous: MenuFilters) -> MenuFilters:
        # 第一步先按明确的取消指令清空对应旧值。否则继承之前的下限、上限和饮食选择。
        low = None if self.clear_price else previous.min_fen
        high = None if self.clear_price else previous.max_fen
        diet = None if self.clear_diet else previous.diet
        values = self.values
        # 第二步用本轮明确值覆盖。例如旧上限 2000 分，本轮只说“不要肉”，新上限依然是 2000。
        return MenuFilters(low if values.min_fen is None else values.min_fen,
                           high if values.max_fen is None else values.max_fen,
                           diet if values.diet is None else values.diet)


# Only phrases with an explicit subject can erase a remembered preference.
# A bare “都行” could concern the price, diet, meal slot or date.
_PRICE_SUBJECT = r"(?:预算|价位|价格|价钱|金额)"
_DROP_PRICE = r"(?:不再?(?:看|管|考虑|限制)|不用(?:看|管|考虑|限制)|取消|去掉|清除|忽略)"
_CLEAR_PRICE = re.compile(
    rf"(?<!别)(?<!不)(?<!不要)(?<!不能)(?<!不想)(?<!不用)(?:"
    rf"{_PRICE_SUBJECT}(?:限制|筛选)?(?:也|就|都|先|暂时)?(?:不限(?:制)?|不设限|随意|无所谓|随便|{_DROP_PRICE})"
    rf"|(?:{_DROP_PRICE}|不限){_PRICE_SUBJECT}(?:限制|筛选)?"
    r"|(?:不用|不必|不要)限价|多少钱(?:都|也)(?:行|可以))"
)
_CLEAR_DIET = re.compile(
    r"(?:荤素|荤的(?:和|、)素的)(?:都|也)?(?:行|可以|随意|不限|无所谓|随便)"
    r"|(?:不挑|不限(?:制)?|不分)荤素|(?:荤的|肉菜|有肉)(?:也|都)(?:行|可以|能吃)"
    r"|(?:不(?:再)?(?:要求|限制)|不用(?:限定|限于))(?:纯素|全素|素食|素菜)"
)
# 要有明确的临时指示和口味对象。“不要忽略我的忌口”“这顿先不管价格”都不放开偏好。
PAUSE_PREFERENCES = re.compile(
    r"(?:(?:这(?:一?[顿餐次]|回)饭?|今天|今晚)(?:就)?(?:先|暂时)?|(?:暂时|先))"
    r"(?:不管|不看|不按|不考虑|不参考|不用(?:管|考虑|参考)|忽略|跳过)"
    r"(?:我(?:的)?)?(?:之前|平时|已?保存)?的?(?:忌口|口味偏好|饮食偏好|口味|偏好)"
    r"(?:来?筛选?)?"
)
_KEEP = re.compile(
    rf"(?:{_PRICE_SUBJECT}|荤素(?:要求)?|饮食(?:要求)?|其他(?:条件)?)(?:不变|照旧|照原来)"
    rf"|(?:别|不|不要|不用)(?:取消|去掉|清除){_PRICE_SUBJECT}(?:限制|筛选)?"
    rf"|(?:还是|按|沿用)(?:刚才|之前|原来)的?{_PRICE_SUBJECT}"
)
_REPLACE_PRICE = re.compile(rf"{_PRICE_SUBJECT}(?:整体|重新)?(?:改成|改为|改到|换成|换为|调整为)")

# Only a complete follow-up may use an unqualified amount as its new budget.
# “那20元呢” is useful with an open menu. “迟到罚20元吗” is a different task.
# The condition is discourse context only when it introduces an explicit amount
# adjustment. “不行就去买电影票” remains a different request.
_CONDITIONAL_ADJUSTMENT = re.compile(
    r"^(?:那)?(?:如果|要是)?(?:实在)?(?:不行|不合适|没有合适的|找不到合适的)"
    r"(?:的话)?[,，]?(?:那就|就)?"
    rf"(?=(?:把)?(?:{_PRICE_SUBJECT}|上限|下限)?(?:{'|'.join(_IMPLICIT_CEILING)}|改成|换成|调到){_NUMBER})"
)
_SHORT_AMOUNT = re.compile(rf"(?:那(?:就)?|改成|换成|调到)?(?P<price>{_AMOUNT})(?:的)?(?:也(?:可以|行|能接受))?(?:呢|吧|吗|[。.!?！？])*$")
_FOLLOWUP_WORDS = re.compile(
    r"(?:[,.，。!?！？、~～]|请问|帮我|把|先|暂时|稍微|我想要|我要|想要|只看|要|想吃|想|我|请|就|那|再|还是|"
    r"换成|改成|改为|调到|看看|看一下|还?有(?:没有|哪些|什么|啥|没)?|好吃|推荐|"
    rf"(?:{_PRICE_SUBJECT}|每份|人均)(?:是|为|在)?|也|可以|行|呢|吗|吧|了|的|和|并且|啊|呀|呗)*+"
)


def _parse(text):
    # 把全角数字等统一成便于匹配的形式。下面的字符位置都以这份处理后的字符串为准。
    text = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)).replace("≤", "<=").replace("≥", ">=")
    # Keep the spans for routing short follow-ups, including a constraint that
    # was superseded in this sentence (“15元以内，算了价格不限”).
    clear_prices = list(_CLEAR_PRICE.finditer(text))
    clear_diets = list(_CLEAR_DIET.finditer(text))
    pauses = list(PAUSE_PREFERENCES.finditer(text))
    keeps = list(_KEEP.finditer(text))
    spans = [m.span() for m in (*clear_prices, *clear_diets, *pauses, *keeps)]
    # 同一句里可以先提出条件再反悔。计算最终范围时，只采纳最后一次取消相应条件以后的值。
    price_start = clear_prices[-1].end() if clear_prices else 0
    diet_start = clear_diets[-1].end() if clear_diets else 0
    diet = None
    for name, pattern in (("vegan", _VEGAN), ("vegetarian", _VEGETARIAN)):
        for match in pattern.finditer(text):
            if not _DENIED_DIET.search(text[:match.start()]):
                if match.start() >= diet_start:
                    diet = diet or name
                spans.append(match.span())

    # 先识别整个价格区间，再读单边上下限。ranges 保存已用过的位置，免得把区间端点重复计算。
    lower, upper, ranges = [], [], []
    for match in _RANGE.finditer(text):
        if not _CURRENCY.search(match.group()) and not _PRICE_CONTEXT.search(text[:match.start()]):
            continue
        if _OTHER_UNITS.match(text[match.end():]):
            continue
        if match.start() >= price_start:
            lower.append(_fen(match["low"]))
            upper.append(_fen(match["high"]))
        ranges.append(match.span())
    spans.extend(ranges)
    suffixes = list(_SUFFIX.finditer(text))
    for match in [*_PREFIX.finditer(text), *suffixes]:
        if any(match.start() < end and match.end() > start for start, end in ranges):
            continue
        if match["op"] == "预算" and any(match.span("price") == m.span("price") for m in suffixes):
            continue
        if not _CURRENCY.search(match["price"]):
            if match["op"] in _IMPLICIT_CEILING or _OTHER_UNITS.match(text[match.end():]):
                continue
        spans.append(match.span())
        if match.start() < price_start:
            continue
        # 严格小于 15 元的最大合法值是 1499 分。这里借助 Python 的 True 可作整数 1 来移动边界。
        op, value = _OPERATORS[match["op"]], _fen(match["price"])
        if op in ("max", "less"):
            upper.append(value - (op == "less"))
        else:
            lower.append(value + (op == "more"))
    if not lower and not upper:
        match = _SHORT_AMOUNT.fullmatch(text)
        if match and _CURRENCY.search(match["price"]):
            upper.append(_fen(match["price"]))
            spans.append(match.span())
    # 多个限制取交集。下限取最大值，上限取最小值，没说的那一端保持 None。
    filters = MenuFilters(max(lower, default=None), min(upper, default=None), diet)
    replace_budget = bool((lower or upper) and _REPLACE_PRICE.search(text))
    update = MenuUpdate(filters, bool(clear_prices) or replace_budget, bool(clear_diets), bool(keeps),
                        pause_preferences=bool(pauses))
    return update, text, spans


def parse_menu_update(text: str) -> MenuUpdate:
    return _parse(text)[0]


def parse_menu_filters(text: str) -> MenuFilters:
    """Compatibility view for a standalone query with no previous preferences."""
    return parse_menu_update(text).values


def is_filter_followup(text: str) -> bool:
    """Recognise an elliptical filter change only; the caller owns conversation context."""
    update, normalized, spans = _parse(text)
    if not update.active:
        return False
    condition = _CONDITIONAL_ADJUSTMENT.match(normalized)
    if condition and (update.values.min_fen is not None or update.values.max_fen is not None):
        spans.append(condition.span())
    # 把已经识别的条件用等长空格盖住，其他字符的位置不变。还剩新主题时不能只当作改筛选条件。
    remaining = list(normalized)
    for start, end in spans:
        remaining[start:end] = " " * (end - start)
    return _FOLLOWUP_WORDS.fullmatch("".join(remaining).replace(" ", "")) is not None
