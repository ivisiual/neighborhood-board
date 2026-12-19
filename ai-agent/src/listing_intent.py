"""Distinguish browsing a category from finding an item or asking about policy."""
from datetime import date
import re
from unicodedata import normalize

from dialogue import outcome
from listing_browse import excluded_by, listing_filter
from menu_filters import is_filter_followup, parse_menu_update
from menu_scope import DAY_TOKEN, MORE, local_today, service_date
from planner import Plan
from post_intent import OUTSIDE_SEARCH, PRIVATE_FIELDS, PUBLISH_COMMAND
from post_search import DAY_SHIFT, SAME_FILTERS, SPAN, TIME_REPLY, post_window, shifted_window


IDLE = re.compile(r"闲置品?|闲物|闲货|二手|旧物|旧货|跳蚤市场|转卖|转让|不用的东西|闲着的东西")
SAMS = re.compile(r"山姆(?:单|团购?)?|拼单|拼团|开团|团购|组团|凑单|拼购|拼车买|一起买|拼(?=些?(?:啥|什么|哪些))")
PROCEDURE = re.compile(
    r"如何|怎么|怎样|为什么|规矩|限制|要求|政策|注意|流程|步骤|能否发布|能不能发|允许|可以发|禁止|"
    r"审核|违规|保证金|赔偿|收费|手续费|退款|垫付|差价|付款|风险|安全|举报|投诉|匿名|联系|交接|"
    r"我想卖|我要卖|我想出|我要出|帮我卖|帮我发|我发的|我的闲置|我的订单|我的帖子|我发布|自己发|"
    r"我想转让|我要转让|我要发|我要开团|能发|可以吗|需要|可见|多久|取消|退订|能卖|能转让"
)
# Strip only browsing language. A remaining product name, rental requirement, etc.
# must go to the directed search, even when the category and time are explicit.
BROWSE_WORDS = re.compile(
    # Polite requests, read actions and audience.
    r"麻烦你?|请问|帮忙|帮我|给我|可不可以|能不能|可以|想要|我想|请|查询|搜索|浏览|盘点|推荐|"
    r"[查搜看找翻逛瞧瞅刷列挑淘](?:一下|出来|出|下)?|一(?=[查搜看找翻逛瞧瞅刷列挑淘])|"
    r"咱们?|我们?|这个|本|小区|社区|邻居们?|住户|街坊|大家|业主|群里|楼里|附近|里面|里|[这那][儿边]|院子?|"
    # Publication, participation and generic, non-product nouns.
    r"有哪些|哪[些个]|什么样?|是否|正在|现在|目前|当前|最新|新增|更新|上架|刚刚?|"
    r"发布|出售|出手|出掉|转手|转出|挂(?:出来|出|上)?|参加|参团|跟团|加入|上车|"
    r"好物|物品|东西|商品|货品|物件|用品|[帖贴]子?|信息|消息|动态|列表|专区|区|市场|货|"
    # Reference words, unqualified browsing and discourse particles.
    r"换成|改成|改查|改看|换到|换回|切换到?|切到|切回|回到|返回|只要?|随便|挨个|不挑|不限|[这那一]批|几个?|全部|所有|一下|"
    r"[有没啥还人新发卖出拼组开跟凑团转上带给能想来下件个样条先再那也就在都的了过吗么呢嘛吧呀啊啦呗点些,.?!、。~]"
)
GROUP_MOTIVE = re.compile(r"(?:一个人|自己|我)?(?:买|吃|用)(?:不了|不完|太多|不划算)")
GENERAL = re.compile(r"(?:不(?:限|挑)|所有|全部)(?:品类|类别|类型|种类|分类)|"
                     r"(?:有|还)?(?:缺|差)(?:几|多少|[一二两三四五\d]+)?(?:个|位)?人|"
                     r"有空位|没满|捡个?漏|淘个?宝|记得|印象中|好(?=几)")
BACKGROUND = re.compile(r".{0,20}(?:先?不(?:找|看|查|买)了|已经.{0,8}了|自己.{1,6}了)|"
                        r"(?:去|逛)山姆的?人(?:多|少)(?:不多|吗|么)?")
ACCEPT = re.compile(r"(?:那|嗯|好(?:的)?[,。]?)?(?:好的?|行|可以|嗯|看看?|要|放宽|扩大)(?:范围|看看?)?[吧呀啊,.?!。]*")
ASK_PREFIX = re.compile(r"^(?:你好[,。]?)?(?:我|麻烦你?)?(?:就是|只是)?(?:想|要)?(?:请问|问问?|咨询|打听|了解)(?:一下|下)?[,。]?")
FOCUS_PREFIX = re.compile(
    r"^(?:那|的|再|这批里?|里面|其中|只要|只|就|换成|换个|改成|改查|改看|换到|换回|切换到?|切到|切回|回到|返回|"
    r"我?想要?|帮我|给我|请|查|看|找|搜|一下|下|还有|有没有|有没|有哪些|有什么|有啥|有|,)*+"
)
CLEAR_FILTER = re.compile(r"(?:不限(?:品类|分类|类别)|全部|所有|都看)(?:,|全部|都|看|查|一下|吧|呢|的|[?。!])*")
CURRENT = re.compile(r"现在|目前|当前|最新|刚刚")
AVAILABLE = re.compile(r"还?(?:没(?:有)?(?:卖掉|卖出|售出|拼满|结束|截单)|(?<!人)在(?:出售|卖|售|拼)|"
                       r"(?:能|可以)(?:买到?|拼单?|参加|加入)|拼得上|开放中?)")
REVISED_DAY = re.compile(rf"(?:不是|不看|不查|不要)(?:{DAY_TOKEN.pattern})的?了?,?(?:而?是)?(?={DAY_TOKEN.pattern}|现在)")
REJECT = re.compile(
    r"(?:先)?(?:(?:别|不要)(?:给我)?推荐?|不是|不要看?|不想[看要]|不看|别看|排除|除了?)"
    r"(?P<name>[\w、]{1,20}?)(?:了|之外|以外)?(?=$|[,。?!]|还有|换成|改看|只[看要])|"
    r"(?P<before>\w{1,12}?)(?:就算了|算了|先?不要了?|先不看了)(?=$|[,。?!])"
)


def exclusions(question, prior):
    """Remove only recognized negative clauses. Do not turn a rejected noun into a search term."""
    omit = []
    incomplete = False

    def reject(match):
        nonlocal incomplete
        name = match["name"] or match["before"]
        if name in ("这个", "那个", "这件", "这个东西"):
            name = prior.get("item") or prior.get("group") or ""
        targets = [listing_filter(noun, prior["category"]) for noun in re.split(r"和|、|以及", name)]
        if not all(targets):
            incomplete |= any(targets)
            return match[0]
        omit.extend(target.get("item") or target["group"] for target in targets)
        return ""

    text = REJECT.sub(reject, question).strip(",")
    if incomplete:
        return None, []
    if omit:
        text = re.sub(r"^(?:而?是|剩下的|其他的?|别的|还有(?:什么|啥|别的|其他的))*+", "", text)
        text = re.sub(r"^都(?:行|可以)[吧呢?!。]*$", "", text)
    return text, omit


def item_filter(rest, category):
    # 只去掉问句两头的衔接词。不能像栏目浏览那样在词中间删字，例如“沙发”中的“发”。
    noun = (IDLE if category == "idle" else SAMS).sub("", rest)
    noun = FOCUS_PREFIX.sub("", noun).rstrip("的吗呢呀啊吧?!。")
    action = "卖" if category == "idle" else "拼"
    noun = re.sub(rf"^人?在?{action}|(?:还有|有)人?{action}$", "", noun)
    noun = re.sub(r"(?:的?[帖贴]子?|类|还有|有哪些|有)$", "", noun)
    if re.fullmatch(r"家具[/、和或]?家电|家电[/、和或]?家具", noun):
        noun = "家具家电"
    return listing_filter(noun, category)


def directed_subject(rest, category):
    """Keep object constraints even in a separate clause. Ignore abandoned topics."""
    parts = re.split(r"[,?!。;]+", rest)
    if len(parts) > 1:
        rest = ",".join(p for p in parts if not BACKGROUND.fullmatch(p))
    residual = IDLE.sub("", rest) if category == "idle" else SAMS.sub("", GROUP_MOTIVE.sub("", rest))
    return BROWSE_WORDS.sub("", GENERAL.sub("", residual))


# 这一层判断要不要按栏目列清单。prior 是上次的浏览条件，ctx 提供统一的本地日期。
def listing_route(text, prior, ctx):
    q = re.sub(r"\s+", "", normalize("NFKC", text))
    if PRIVATE_FIELDS.search(q) or PUBLISH_COMMAND.search(q) or OUTSIDE_SEARCH.search(q) or PROCEDURE.search(q):
        return None
    q = ASK_PREFIX.sub("", q)
    # 前半句仅撤掉原菜单预算时，按后半句明确指定的新栏目查帖。
    prefix, _, following = q.partition(",")
    if ((IDLE.search(following) or SAMS.search(following)) and is_filter_followup(prefix)
            and parse_menu_update(prefix).clear_price):
        q = following
    if prior:
        q = SAME_FILTERS.sub("", q)
        q = re.sub(r"^都不要了,(?=.*(?:闲置|二手|拼单|山姆))", "", q)
        q = re.sub(r"^(?:不对,?|我说的?是?|我指的?是?)+", "", REVISED_DAY.sub("", q))
    q = re.sub(r"^(?:先)?(?:不要|不看|不查|不找)(?:闲置|二手|拼单|山姆)(?:物品|帖|了)*,?"
               r"(?:(?:改|换|只|就)?(?:看|查|找)|换成|改成|切换?到)", "", q)
    scope = prior
    if IDLE.search(q):
        scope = {"category": "idle"}
    elif SAMS.search(q):
        scope = {"category": "sams"}
    if prior and scope["category"] == prior["category"]:
        scope = prior
    q, omitted = exclusions(q, scope) if scope else (q, [])
    if q is None:
        return outcome("clarify", "有些物品我还不能准确排除。可以直接说想看哪种商品吗？",
                       {"listing": prior} if prior else {})
    available = bool(AVAILABLE.search(q))
    current = available or CURRENT.search(q)
    idle, sams = IDLE.search(q), SAMS.search(q)
    shift = DAY_SHIFT.search(q)
    q = DAY_SHIFT.sub("", q)
    period = SPAN.search(q) or DAY_TOKEN.search(q)
    rest = CURRENT.sub("", AVAILABLE.sub("", DAY_TOKEN.sub("", SPAN.sub("", q))))
    # 同时提到两个栏目时不在这里替用户任选一个。返回 None 让后续路由继续处理。
    if idle and sams:
        return None
    retain_dates = prior and not (period or shift or current)
    if idle or sams:
        category = "idle" if idle else "sams"
        # “有哪些闲置”和“闲置塑料杯”不同。指定物品时要按主题找，不应随便列出几条最新闲置。
        subject = directed_subject(rest, category)
        extra = item_filter(rest, category)
        if not extra:
            fallback = listing_filter(subject, category)
            extra = fallback if "group" in fallback else {}
        if subject and "group" not in extra:
            # 时间、礼貌用语与“有……吗”不影响具体物品检索。避免分类模型把“电饭煲”当成餐食。
            lookup = re.sub(r"^(?:请|麻烦)?(?:帮我)?(?:查查?|搜搜?|看看?|找找?)(?:一下|下)?", "", q)
            item = r"(?:二手|闲置)的?\w{1,12}"
            specific = re.fullmatch(rf"{item}[?]?", lookup) or re.fullmatch(
                rf"有(?:没有|没|哪些|什么|啥)?(?:人|邻居)?{item}[?]?", SPAN.sub("", lookup))
            direct = specific and not (shift or omitted or available or (prior and prior.get("excluded"))) and (
                not prior or period) and not re.search(
                r"能|可|要|是否|为啥|发|买卖|平台|交易|意思|算|价格|多少钱|是什么|有哪些要求", lookup)
            # 主题检索中“今天”可能指当前在售。只有原检索支持相同的日期限制时才可委托。
            if direct and (not period or post_window(q, local_today(ctx))[0] is not None):
                return {"plan": Plan(intent="posts"), "text": lookup}
            if not extra:
                if shift:
                    return outcome("clarify", "要找哪天发布的物品？请说出日期和物品名称。", {})
                return None
    elif prior:
        category = prior["category"]
        extra = item_filter(rest, category)
        narrowed = bool(extra) or CLEAR_FILTER.fullmatch(rest)
        if not narrowed:
            extra = {k: prior[k] for k in ("group", "item") if k in prior}
        if not (omitted or shift) and (MORE.fullmatch(q) or re.fullmatch(r"(?:再来|再看|再发)(?:几|三|两)条[吧呢?]?", q)):
            if not prior["more"]:
                if prior.get("suggested"):
                    return outcome("text", f"刚才的范围内没有其他帖子。要改查{prior['suggested']}的吗？",
                                   {"listing": prior})
                return outcome("text", "这个范围的帖子已经看完了，可以换个日期再查。", {"listing": prior})
            return {"plan": Plan(intent="posts"), "listing": {**prior, "offset": prior["offset"] + 3}}
        if re.fullmatch(r"(?:那|再|想)?(?:换|改)(?:个|一下)?(?:时间|日期|日子)[吧呢?]?", q):
            return outcome("clarify", "想看哪天发布的帖子？可以说「昨天」或「最近七天」。", {"listing": prior})
        if not (shift or omitted or current) and prior.get("suggested") and ACCEPT.fullmatch(q):
            q = prior["suggested"]
            retain_dates = False
        elif not (narrowed or (period or shift or current or omitted)
                  and (TIME_REPLY.fullmatch(rest) or not BROWSE_WORDS.sub("", rest))):
            return None
    else:
        return None

    # 排除条件只在本轮栏目中延续。切换栏目或主动恢复全部时清除，不把任意原话存进状态。
    same_category = prior and prior["category"] == category
    if (same_category or omitted) and not CLEAR_FILTER.fullmatch(rest):
        selected = extra.get("item") or extra.get("group")
        previous = prior.get("excluded", ()) if same_category else ()
        excluded = [name for name in previous if not selected or not excluded_by(selected, name)]
        excluded = list(dict.fromkeys([*excluded, *omitted]))
        if selected and any(excluded_by(selected, name) for name in omitted):
            extra = {}
        if excluded:
            extra["excluded"] = excluded
    if (available and (period or shift)) or (same_category and prior.get("openOnly") and not current):
        extra["openOnly"] = True
    # 切换栏目、物品和分类只重置翻页。只有明确换日期、改看当前开放或接受扩大范围时重算时间。
    if retain_dates:
        return {"plan": Plan(intent="posts"), "listing": {
            "category": category, "start": prior["start"], "end": prior["end"], "offset": 0, **extra}}
    today = local_today(ctx)
    day = service_date(q, ctx)
    # 在读取工具前确认日期有效。未来还没发生的发帖记录不能当作已经可检索的资料。
    if day == "invalid" or (day and date.fromisoformat(day) > today):
        prompt = ("想看哪天发布的帖子？可以说「昨天」或「最近七天」。" if day == "invalid"
                  else "只能查已经发布的帖子。想看看今天的吗？")
        return outcome("clarify", prompt, {"listing": {"category": category, "start": None,
                         "end": today.isoformat(), "more": False, "offset": 0, **extra,
                         "suggested": None if day == "invalid" else "今天"}})
    if shift:
        window = shifted_window(prior, shift, today)
        if not window or period:
            return outcome("clarify", "要看哪天发布的帖子？请指定今天或更早的日期。", {"listing": prior} if prior else {})
        start, end = window
    elif day:
        start = end = date.fromisoformat(day)
    else:
        start, end = post_window(q, today)
    scope = {"category": category, "start": start.isoformat() if start else None,
             "end": end.isoformat(), "offset": 0, **extra}
    # intent 都是 posts。有没有附带 listing 则决定了 post_skill 走栏目浏览还是具体主题检索。
    return {"plan": Plan(intent="posts"), "listing": scope}
