"""Shared turn handling: greetings, capability limits, asides and workflow memory."""

import re

from capabilities import INTERCEPTORS, SKILL_ANCHORS, WORKFLOWS
from menu_filters import is_filter_followup, parse_menu_update
from menu_scope import DAY_TOKEN, EXTRA_MEAL, MORE, SLOTS, extra_period, has_menu_context, menu_detail, menu_scope_followup
from planner import QUANTITY, authoritative_intent, personal_order_query
from post_intent import explicit_peer_lookup, is_weather_forecast, should_search_posts


GREETING = re.compile(
    r"^(?:你好|您好|嗨|哈啰|哈喽|早上好|下午好|晚上好|在吗|有人吗|hi|hello)"
    r"[呀啊哦吗嘛呢!！。?？~～\s]*$",
    re.IGNORECASE,
)
THANKS = re.compile(
    r"^(?:谢谢你?|谢谢啦|多谢|感谢你?|辛苦了|麻烦了|太感谢了)[呀啊哦啦!！。?？~～\s]*$"
)
# Match whole questions so a named person, specific rule or booking stays on its own route.
ASSISTANT_IDENTITY = re.compile(
    r"(?:你|您)(?:是谁|是哪(?:位|个)|叫(?:什么|啥)(?:名字)?|是(?:什么|啥)助手|是(?:个)?(?:机器人|AI|人工智能|真人|管理员))"
    r"|(?:怎么|如何)称呼(?:你|您)|(?:简单)?(?:自我介绍|介绍(?:一下)?你自己)(?:一下)?",
    re.IGNORECASE,
)
ASSISTANT_CAPABILITIES = re.compile(
    r"(?:你|您)(?:都)?(?:能|会|可以)(?:帮我|替我|为我)?(?:做|干|查(?:询)?|回答)?(?:点|些)?(?:什么|啥|哪些)(?:事情|事|问题)?"
    r"|(?:你|您)(?:是(?:做|干)(?:什么|啥|嘛)的|(?:能|可以)(?:帮我干嘛|帮(?:我)?(?:些|什么|上什么)忙))"
    r"|(?:你|您)(?:都)?有(?:哪些|什么|啥)(?:功能|本事|用处|用)|我(?:能|可以)问你(?:点|些)?(?:什么|啥)"
)
ADMIN = r"(?:(?:我们|咱们|这个|本|咱)?(?:小区|社区)的?)?(?:群)?管理员"
ADMIN_CONTACT = re.compile(
    rf"(?:你知道)?{ADMIN}(?:是谁|是哪[位个]|叫什么(?:名字)?|在哪[里儿]?|怎么(?:联系|找)|的?联系方式(?:是什么)?)"
    rf"|谁是{ADMIN}|(?:(?:我)?(?:想|要)|(?:我)?(?:怎么|怎样|如何|在哪[儿里]?|去哪里)(?:才能|可以|能)?)?"
    rf"(?:找到?|联系(?:上)?){ADMIN}"
)

# Topics no resident assistant can look up. Meal words are not in this list.
EXTERNAL = (
    ("weather", re.compile(r"天气|下雨|降雨|气温|下雪|台风|冷不冷|热不热|雾霾|空气质量"),
     "我目前查不了实时天气。"),
    ("movies", re.compile(r"电影|影院|排片|票房|电影院"),
     "我目前查不了电影场次。"),
    ("transport", re.compile(r"高铁|动车|火车|航班|机票|车票|路况|堵车|堵不堵|塞车|交通拥堵"),
     "我查不了实时交通和票务信息。"),
    ("tickets", re.compile(r"门票|票价"), "我查不了场馆的票价或余票。"),
    ("market", re.compile(r"金价|黄金|股价|股票|汇率|基金|比特币|油价"),
     "我目前查不了实时金价或行情。"),
)
POLICY_OBJECT = re.compile(r"规则|规定|取消|退订|退货|换货|入区|审核|取餐|订单|售后|政策|须知|流程|退款|小区|社区|物业|份数|草稿|公约|发帖|拼单|闲置|二手|留言|取饭|迟到")
DAY_MENTION = re.compile(r"大后天|[今明后昨前][天日早晚]|周末|周[一二三四五六日天]")
QUESTION = re.compile(r"吗|么|几点|几时|多久|有没有|会不会|能不能|怎样|怎么样")
MENU_ELLIPSIS = re.compile(r"(?:那|呢|呀|还有什么|有什么|还有啥|有啥|还能订什么|能订什么|可订什么|\s)*")

REQUEST_BREAK = re.compile(r"[，,。；;！？!?\n]+|顺便|另外|再问(?:一下)?|还想(?:问|知道)")
PRICE_QUERY = re.compile(
    r"多少钱|(?:什么|啥)价(?:格|钱)?|几块钱|卖多少|(?:价钱|价格|单价)(?:是|要)?(?:多少(?:钱)?|几块(?:钱)?)?"
)
# A bare price question may refer back to a dish. An unrelated named object may not.
PRICE_REFERENCE = re.compile(
    r"(?:请问|那|这个|这份|那份|这个菜|它|现在|当前|一份|套餐|的|要|是|还|卖|呀|呢|吗|啊|吧|\s)*"
)

# A resident can ask about visibility without requesting anyone's personal data.
# Only a complete question about the speaker's own field may be used as a rule query.
OWN_VISIBILITY = re.compile(
    r"(?:请问)?(?:(?:我)?(?:没(?:有)?|不|未)?(?:勾选了?|勾了?|选了?|打开了?)?匿名(?:留言)?"
    r"(?:以后|之后|后|时)?[，,]?)?"
    r"(?:别人|其他(?:人|住户|邻居)|邻居|帖主|管理员|谁)(?:能不能|能|会|可以)?(?:看到|看见|看得到|知道)"
    r"我(?:的|家|在留言里填的|匿名留言的)?(?P<field>真实昵称|群昵称|昵称|姓名|名字|门牌号?|住址|地址|楼栋|房间号)"
    r"(?:吗|么|呢)?[？?。]?"
)


# “没勾匿名，别人能看到我的名字吗”问的是可见范围。先把这类问题改成便于检索的规则主题。
# 改写只负责提问，真正的可见范围仍然要由已发布材料作答。
def visibility_topic(text):
    def rule_question(match):
        if match["field"] in ("真实昵称", "群昵称", "昵称", "姓名", "名字"):
            return "留言署名和真实昵称对谁可见"
        return "留言的住址选填栏和正文对谁可见"

    match = OWN_VISIBILITY.fullmatch(text)
    if match:
        return rule_question(match)

    # Preserve unrelated or private requests for the full-turn privacy check. An
    # independent weather/traffic question can still receive its usual local reply.
    parts = [part.strip() for part in REQUEST_BREAK.split(text) if part.strip()]
    normalized = []
    for part in parts:
        match = OWN_VISIBILITY.fullmatch(part)
        if match:
            normalized.append(rule_question(match))
        elif external_reply(part):
            normalized.append(part)
        else:
            # 有任何无法安全归类的片段，就把整句交还给后续检查，避免改写时遗漏敏感请求。
            return text
    return "，".join(normalized) if normalized != parts else text


MODEL_FALLBACK = "助手暂时连接不上模型，请稍后再试。"
NO_RULE = "现有资料里没有找到能回答这个问题的依据，可以查看已发布的说明或联系管理员。"


# 全部技能共用的回复骨架。**fields 把具名的可选数据收集到一个字典，例如 offers=菜品列表。
def reply(kind, text, **fields):
    body = {"kind": kind, "text": text, "citations": []}
    # update 会按键覆盖默认值，所以知识问答可以在这里带上真正的 citations。
    body.update(fields)
    return body


# 图节点同时写两份结果。reply 供界面显示，memory 供下一轮使用。未传记忆时这里给空字典。
def outcome(kind, text, memory=None, **fields):
    return {"reply": reply(kind, text, **fields), "memory": memory or {}}


# 先区分模型暂时不可用和查不到规则。后一种情况才由 no_rule 标记 faq_unanswered。
def model_fallback(memory=None):
    return outcome("fallback", MODEL_FALLBACK, memory)


def no_rule(memory=None, message=NO_RULE):
    return outcome("fallback", message, memory, event="faq_unanswered")


def preserved(memory, profile):
    """Keep a booking that is underway. A menu list alone does not survive another topic."""
    # 插问规则时可以留下独立的草稿编号。只有订餐进行中才额外保留工作流声明的字段。
    allowed = {"draftId"}
    if memory.get("booking") or memory.get("offerId"):
        for name in profile.workflows:
            allowed.update(WORKFLOWS[name]["memory"])
    # 用白名单重建字典，避免之前浏览的帖子、规则序号或菜单列表被无条件带入新话题。
    return {key: memory[key] for key in allowed if key in memory and memory[key] not in (None, "", [])}


def social_reply(text, profile):
    if GREETING.fullmatch(text):
        return profile.greeting
    if THANKS.fullmatch(text):
        return profile.thanks
    return None


def external_reply(text):
    if is_weather_forecast(text):
        return "我目前查不了实时天气。"
    for _name, pattern, sentence in EXTERNAL:
        if pattern.search(text):
            return sentence
    return None


def mentions_business(text, profile):
    """Look for a business object, not just a verb such as ‘订’ shared with ticket booking."""
    if POLICY_OBJECT.search(text) or ("get_my_orders" in profile.skills and personal_order_query(text)):
        return True
    return "search_offers" in profile.skills and bool(SKILL_ANCHORS["search_offers"].search(text))


def limit_reply(text, profile):
    for limit in profile.limits:
        if limit.unless_skill and limit.unless_skill in profile.skills:
            continue
        if limit.pattern.search(text):
            return limit.reply
    return None


# 自我介绍、能力范围和管理员联系信息取自当前助手配置。可在两个 profile 间对比回答。
def service_information(text, profile):
    """Describe this assistant or its public contact channel without calling a model."""
    question = text.removeprefix("请问").strip().rstrip("呀啊呢嘛吗哦啦～~ ")
    if ASSISTANT_IDENTITY.fullmatch(question):
        return profile.help_replies.get("identity", f"我是{profile.title}。")
    if ASSISTANT_CAPABILITIES.fullmatch(question):
        return profile.help_replies.get("capabilities", profile.greeting)
    if ADMIN_CONTACT.fullmatch(question):
        return profile.help_replies.get("admin_contact")
    return None


# A direct request for a menu can be served locally even without a booking workflow.
MENU_OVERVIEW = re.compile(
    rf"(?:那|请问|帮我)?(?:(?:{DAY_TOKEN.pattern})\s*)?(?:午餐|晚餐|午饭|晚饭|中午|晚上)?"
    r"(?:有(?:什么|哪些|啥)(?:好吃的|(?:好吃的|可订的)?(?:饭|菜|餐食|套餐))|(?:看一下|看看|查一下|查|看)(?:今天的|全部|所有)?菜单|全部菜单)"
    rf"|(?:请问|帮我)?(?:看一下|看看|查一下|查|看)?(?:{DAY_TOKEN.pattern})\s*(?:的)?(?:午餐|晚餐|午饭|晚饭|中午|晚上)?(?:菜单|吃了?(?:什么|啥))"
)
# A price in a rule or a personal order is not a menu budget.
NON_MENU_SUBJECT = re.compile(r"订单|罚款|违约|迟到|退款|退订|扣费|配送费|规则|规定|政策|公约|投诉")


# 这里决定是否值得查菜单。价格范围解析和对真实菜品的过滤分别发生在 menu_filters 和 meal_skill。
def menu_browse_request(text, memory):
    question = text.strip().rstrip("？?。！!呢呀啊吧 ")
    if MENU_OVERVIEW.fullmatch(question):
        return True
    if NON_MENU_SUBJECT.search(text) or external_reply(text) or personal_order_query(text):
        return False
    # “二手电饭锅”也含有“饭”，有明确交易对象时不能沿用菜单预算。
    if re.search(r"闲置|二手|转让|转租|求购", question):
        return False
    if (not re.search(r"帮我订|我要订|来一份|能否|怎么|有人|卖过|拼单|帖子|发过", question)
            and re.search(r"(?:有啥|有什么|有哪些|供应?过哪些|供应什么|吃啥|吃什么).{0,8}(?:饭|菜|餐|吃的|能订|预订)|"
                          r"(?:可预订|能订|可订)的?(?:午餐|晚餐|菜单|菜|饭|餐食)", question)):
        return True
    browsing = "candidateIds" in memory or "menuScope" in memory or memory.get("menuFilters")
    # “还有吗”“第二个多少钱”能否独立解释，取决于之前是否真的浏览过菜单。
    if browsing and (menu_detail(text, memory) or MORE.fullmatch(text)
                     or (not memory.get("booking") and menu_scope_followup(text))):
        return True
    update = parse_menu_update(text)
    if not update.active:
        return False
    if update.values.diet or SKILL_ANCHORS["search_offers"].search(text):
        return True
    # 保存偏好后直接说“这顿先不管忌口”，即使还没有菜单也可以开始查菜。
    if update.pause_preferences and (is_filter_followup(text) or "吃啥" in question):
        return True
    # “今天有啥15块以内的”只在浏览菜单时承接。这里只移除日期和餐次来辨认追问，
    # 查询仍使用原句，以便调整日期、保留未改动的餐别和饮食条件。
    return bool(browsing and (update.clear_diet or is_filter_followup(SLOTS.sub("", DAY_TOKEN.sub("", text)))))


# Asking how the platform handles an issue uses published policy. The same object
# in a request for somebody's listing (e.g. a found pet) belongs to post discovery.
PROCEDURE = re.compile(
    r"(?:怎么|如何|怎样)(?:处理|办理|操作|发布|发帖|反映|反馈|举报|投诉|约.{0,3}(?:见面|碰头|交接)|联系.{0,3}交接)"
)
PLATFORM_ACTION = re.compile(r"(?:点|用|按).{0,7}(?:预订|下单|提交|退款).{0,3}(?:按钮|入口)|"
                             r"(?:私密|匿名|私信|留言署名).{0,18}(?:可见|可[以]?看|能看|能读|公开)")
SERVICE_INFORMATION = re.compile(r"取餐|取饭|确认卡|官方|公告|(?:碰头|交接).{0,12}(?:注意|怎么|如何|在哪)|"
                                 r"(?:怎么办|需要注意).{0,8}(?:碰头|交接)")
# A resident often supplies the reason for asking about the weather in a separate clause.
# Keep actual requests in compound turns, including "我在找..." and "帮我订...".
WEATHER_BACKGROUND = re.compile(r"(?:因为)?(?:我(?:们|家(?:人|孩子|小孩|娃)?)?|孩子们?)(?:现在|一会儿|明天|周末)?"
                               r"(?:在(?!找|搜|查|借|订)|正准备去|准备去|打算去|计划去|参加|要去).{1,35}")
INDEPENDENT_REQUEST = re.compile(r"帮我|想问|我想|我要|查|找|搜|问|有没有|哪|吗|呢|能否|能不能|[？?]")
EXPLICIT_POST_LOOKUP = re.compile(r"搜(?:索)?|找(?:找|一下).{0,18}帖|有没有.{0,8}(?:发过|帖子)|分享过")
MEAL_LISTING = re.compile(
    rf"(?:请|帮我|想|那就|最近|看看|找找|找|查|小区|有(?:没有)?人|邻居|发过|卖过?|的)*+"
    rf"(?:{EXTRA_MEAL.pattern})(?:的?帖子?|吗|呢|[？?。])*+"
)


# 先检查部署是否允许查帖，再排除明确查单和放弃操作。通过检查后，才需要判断找帖意图。
def post_request(text, profile):
    if "search_posts" not in profile.skills:
        return False
    if authoritative_intent(text, profile.lexicon) in ("orders", "decline"):
        return False
    if MEAL_LISTING.fullmatch(text) and re.search(r"帖|卖|发过", text):
        return True
    if ((PROCEDURE.search(text) or SERVICE_INFORMATION.search(text) or PLATFORM_ACTION.search(text))
            and not EXPLICIT_POST_LOOKUP.search(text) and not explicit_peer_lookup(text)):
        return False
    # should_search_posts 还会结合本地分类器判断。这里没有去数据库读任何一条帖子。
    return should_search_posts(text)


def supported_request(text, profile, memory=None):
    """Keep the supported question intact for retrieval or tools, and reply to independent limits."""
    # 试着拆开“今天天气怎么样，今晚有什么饭”。questions 留下能处理的问题，
    # notices 收集要对住户说的能力限制，omitted 保存被拆出去的原句，供后续核对预订意图。
    questions, notices, omitted = [], [], []
    parts = [part.strip() for part in REQUEST_BREAK.split(text) if part.strip()]
    for i, part in enumerate(parts):
        if (i + 1 < len(parts) and is_weather_forecast(parts[i + 1])
                and WEATHER_BACKGROUND.fullmatch(part) and not INDEPENDENT_REQUEST.search(part)):
            continue
        notice = service_information(part, profile) or limit_reply(part, profile)
        if not notice and not mentions_business(part, profile):
            notice = external_reply(part)
            if not notice and "search_offers" in profile.skills and (
                    menu_browse_request(part, memory or {})
                    or extra_period(part, browsing=has_menu_context(memory or {}))):
                questions.append(part)
                continue
            if not notice and "search_offers" in profile.skills and PRICE_QUERY.search(part):
                subject = QUANTITY.sub("", PRICE_QUERY.sub("", part))
                if not PRICE_REFERENCE.fullmatch(subject):
                    notice = "我只能查询本小区菜单上的餐食价格。"
            if (not notice and "search_offers" in profile.skills and DAY_MENTION.search(part)
                    and QUESTION.search(part) and not MENU_ELLIPSIS.fullmatch(DAY_MENTION.sub("", part))):
                notice = "这个问题我暂时帮不上忙。我可以查本小区的菜单和订餐规则。"
            # “最近有人转租吗”也有时间词。若实际在找邻居的帖子，不能因带时间就判成外部问题。
            if notice and post_request(part, profile):
                notice = None
        if notice:
            omitted.append(part)
            if notice not in notices:
                notices.append(notice)
        else:
            questions.append(part)
    # 没有额外提示时直接返回完整原句，避免拆分操作改变标点或语义。
    if not notices:
        return text, "", ()
    # A deployment selects its profile; a standalone request to switch it is not a knowledge query.
    questions = [part for part in questions
                 if not GREETING.fullmatch(part)
                 and not re.fullmatch(r"(?:请)?(?:改用|切换到?)\s*[a-z][a-z0-9_]*", part, re.I)]
    return "，".join(questions), "".join(notices), tuple(omitted)


def local_turn(text, memory, profile):
    """Handle social turns and workflow-specific controls before calling a planner."""
    # 优先本地回答问候。下面只遍历当前助手已配置的工作流，因此售后助手不会自然获得订餐能力。
    social = social_reply(text, profile)
    if social:
        return {"reply": reply("text", social)}
    for name in profile.workflows:
        intercept = INTERCEPTORS.get(name)
        if intercept is not None:
            decided = intercept(text, memory, profile)
            # 拦截器可能已经准备好 reply，也可能只给一个 plan。agentflow 还会据此选择下一站。
            if decided is not None:
                return decided
    return None
