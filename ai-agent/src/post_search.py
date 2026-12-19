"""Resident-to-resident post retrieval on the authorized rows supplied for this turn."""

# 阅读路线｜先读 answer_posts 的主循环，再回头查具体匹配规则。这个文件只处理本轮获准查看的帖子。
# 以“过去十天有没有人卖过猪脚饭？”为例，先算发布日期，再判断帖子是否提供出售证据，
# 然后比较菜名、按相关度和日期排序，最后返回一段文字和可点开的原帖引用。
# 上游 post_skill.search_post_evidence 负责取数据。这里的分数来自词组和业务条件，不需要向量数据库。
import math
import re
import unicodedata
from collections import Counter
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

# 借用场景还要识别物品别名、用途和时间限制，单独交给 post_loan_match 处理。
from post_loan_match import loan_evidence, loan_request


# 日期统一以小区所在地的上海时区计算。服务器在别的时区也应得到同一个“今天”。
SHANGHAI = ZoneInfo("Asia/Shanghai")
POST_LEAD = "找到了，可以点开下面的原帖看详情。"
# _NUM 只定义数字长什么样。下面用 rf 字符串把这段模式嵌入日期表达式。
_NUM = r"[零〇一二两三四五六七八九十百\d]+"
# 修改已有查询时，先提取平移量，再解析日期范围。“前两天”仍是一个区间，“往前两天”才是平移。
SAME_FILTERS = re.compile(r"(?:按(?:照)?|沿用|照着?)?(?:同样|相同|原来?|刚才|之前)的?(?:筛选)?条件|"
                          r"(?:其[他它](?:筛选)?(?:条件)?|条件)都?不变")
DAY_SHIFT = re.compile(
    rf"(?:整段|整体)?(?P<direction>(?:往|向)[前后](?:挪动?|移动?|推)?|[前后](?:挪动?|移动?)|提前|延后|推后)"
    rf"(?P<days>{_NUM})[天日]"
    r"|[前后上下][一1][天日]|第[二2]天"
)
# (?P<n>...) 和 (?P<unit>...) 是命名捕获组。“过去十天”能分别取到“十”和“天”。
SPAN = re.compile(rf"(?:最近|过去|近|这|前)\s*(?P<n>{_NUM})\s*个?(?P<unit>星期|礼拜|天|日|周|月|年)"
                  r"|最近|近期|这几天|这两天|这周|本周|上周|这个月|本月|上个月|上月|前天|昨天|今天")
# 去掉时间表达后，剩余部分只有这些口语词时，才有理由把它视为单纯修改时间的追问。
TIME_REPLY = re.compile(
    r"(?:那|如果|要是|只|就|想|改成|改看|改查|换成|换到|换|看|查|是|范围|内|刚|新|才|"
    r"发(?:布|帖)?|贴|出来|上来|过|的|呢|吧|吗|呀|啊|[，,。！？?!\s])*"
)
# 是否追溯已经结束的帖子，和查询几天是两个问题。“卖过”暗示历史，“最近”只明确时间范围。
HISTORICAL = re.compile(r"卖过|出过|租过|发过|写过|转让过|转租过|供应过|出现过|找过|借过|开过团|分享过|"
                        r"以前|曾经|历史|往期|过去|之前|上个?月|上周|昨天|前天")
_DIGITS = {ch: i for i, ch in enumerate("零一二三四五六七八九")} | {"两": 2, "〇": 0}


# 解析相对时间中的常见数字。下面是针对十、百单位的简化写法，不能用来转换所有中文数字格式。
def _count(text):
    # 对纯 ASCII 数字先截取再转整数，并设置上限，避免用超长数字做日期运算。
    if text.isascii() and text.isdecimal():
        return min(int(text[:5]), 3660)
    value = digit = 0
    # 以“二十三”为例，“二”先放进 digit，读到“十”累计 20 并清空 digit，最后再加 3。
    for char in text:
        if char in ("十", "百"):
            # “十天”省略了前面的“一”。digit 仍为 0 时用 1 作为系数，所以“十”可得到 10。
            value += (digit or 1) * (10 if char == "十" else 100)
            digit = 0
        else:
            digit = _DIGITS.get(char, 0)
    return value + digit


def shifted_window(previous, shift, today):
    """Shift both dates together. An ambiguous or future window requires clarification."""
    start = end = today
    if previous and previous.get("start"):
        start, end = date.fromisoformat(previous["start"]), date.fromisoformat(previous["end"])
    # “前一天”需要一个确定的起点。“往前挪两天”则可以平移整个区间。
    if (not shift["direction"] and start != end) or DAY_SHIFT.search(shift.string, shift.end()):
        return None
    count = _count(shift["days"]) if shift["days"] else 1
    if not 1 <= count <= 3660:
        return None
    delta = timedelta(days=-count if "前" in shift[0] or shift[0].startswith("上") else count)
    try:
        start, end = start + delta, end + delta
    except OverflowError:
        return None
    return (start, end) if end <= today else None


# 返回 (最早发布日期, 最晚发布日期)，两端都算。第一个值为 None 代表不额外限定最早那天。
def post_window(question, today=None):
    """Inclusive publication dates in Shanghai. A goal for today is not a publication filter."""
    # today 可以由测试传入固定日期。这样同一句样例不会因为测试跨过午夜而改变预期。
    end = today or datetime.now(SHANGHAI).date()
    match = SPAN.search(question)
    if not match:
        return None, end
    word = match.group()
    # 数字加单位表示滚动时间段，月按 30 天、年按 365 天估算。下方“上个月”则按自然月计算。
    if match["n"]:
        days = _count(match["n"]) * {"天": 1, "日": 1, "周": 7, "礼拜": 7, "星期": 7, "月": 30, "年": 365}[match["unit"]]
        # 假设今天是 12 月 19 日，“过去十天”含今天，所以往前减 9 天，从 10 日算到 19 日。
        return end - timedelta(days=max(0, min(days, 3660) - 1)), end
    # “今天想减肥”里的今天修饰目标，昨天发布的活动也可能合适。“今天发布的帖子”才明确限定发布日期。
    if word == "今天":
        if not re.search(r"今天.{0,8}(?:发布|发帖|发的|发了)|今天的帖", question):
            return None, end
        return end, end
    # “昨天”只对应一个自然日，故起止日期相同。它和包含今天在内的“最近两天”不同。
    if word in ("昨天", "前天"):
        day = end - timedelta(days=1 if word == "昨天" else 2)
        return day, day
    # weekday() 周一为 0，减去这个偏移即可得到本周一。上周是再往前七天到本周一的前一天。
    if word in ("本周", "这周", "上周"):
        first = end - timedelta(days=end.weekday())
        return (first - timedelta(days=7), first - timedelta(days=1)) if word == "上周" else (first, end)
    # 先定位本月第一天，再减一天得到上月最后一天。这样不需要手算大小月，也能处理跨年。
    if word in ("上月", "上个月", "本月", "这个月"):
        first = end.replace(day=1)
        if word.startswith("上"):
            last = first - timedelta(days=1)
            return last.replace(day=1), last
        return first, end
    # 对未明确数量的“最近”“近期”等默认看含今天的七天。带具体数量的表达前面已经处理。
    return end - timedelta(days=1 if word == "这两天" else 6), end


# 一句只改一次时间才承接。比如“那上周呢”去掉“上周”后只剩语气词，“上周有人修车吗”则另有主题。
def is_post_time_followup(text):
    return len(SPAN.findall(text)) == 1 and TIME_REPLY.fullmatch(SPAN.sub("", text)) is not None


# 这个函数只重写检索问题，不读库。返回 None 表示没有把握沿用上文，留给图里的其他路由继续判断。
def refine_post_question(text, previous=None):
    if not previous:
        return None
    # 如果上轮问减脂，本轮“先看吃的”是在选方向。保留已有时间范围，收窄到清淡餐食或运动邀约。
    if GOAL.search(previous):
        cleaned = text.strip(" ，,。？！?!")
        choice = GOAL_CHOICE.fullmatch(cleaned)
        if choice:
            direction = "清淡餐食" if choice["food"] else "运动搭子"
            when = SPAN.search(previous)
            return (when.group() if when else "") + "减脂只找" + direction
    # 除了上述方向选择，这里只接受纯时间追问，避免用旧帖子主题覆盖用户新问的物品。
    if not is_post_time_followup(text):
        return None
    # 先删旧时间再加新时间。拼成“最近三天卖过猪脚饭”，不会把两个互相冲突的时间范围都留在问题里。
    subject = SPAN.sub("", previous).strip(" ，,。?!！？")
    if not subject:
        return None
    replacement = SPAN.search(text).group()
    # 单独追问“今天呢”已经明确是在改发布日期。改为“近一天”后，post_window 会给出同一天的上下界。
    if replacement == "今天" and not re.search(r"发布|发帖|发的", subject):
        replacement = "近一天"
    return replacement + subject


# 这个判断也用于上游取帖。历史问题允许考虑已关闭记录，回答时还要提醒当前状态可能不同。
def is_historical_question(question):
    return HISTORICAL.search(question) is not None


# Equivalences for common neighborhood terms. Object forms remain specific: a paper cup
# is not a plastic cup, a parking space is not a flat, and pork soup is not a rice meal.
# 每个键是统一写法，值是认为等价的说法。查询和帖子都会经过同一份词典，例如“猪手饭”归到“猪脚饭”。
_ALIASES = {
    "早餐": ("早餐", "早饭"),
    "夜宵": ("夜宵", "宵夜"),
    "猪脚饭": ("猪脚盖浇饭", "猪脚盖饭", "猪蹄盖饭", "猪手盖饭", "猪蹄饭", "猪手饭", "猪脚饭"),
    "塑料杯": ("塑胶杯子", "塑料杯子", "塑胶杯", "塑料杯"),
    "门禁卡": ("门禁卡", "门卡", "小区出入卡"),
    "自行车": ("自行车", "单车", "脚踏车"),
    # Match the complete action before a following tool alias can consume its last
    # character (二手电钻, 转手电钻 versus 手电钻).
    # 先匹配“二手”这个完整词，防止“二手电钻”被错误地拆成“二”和“手电钻”。
    "二手": ("二手",),
    "转手": ("转手",),
    "电钻": ("电钻", "手电钻"),
    "维修": ("修理", "维修", "修一下", "修一修"),
    "车位": ("停车位", "停车泊位", "车位"),
    "整租": ("整套出租", "整套转租", "整套招租", "整租"),
    "合租": ("招室友", "找室友", "寻室友", "合租"),
    "养狗": ("带小狗", "带狗", "养犬", "养狗"),
    "养猫": ("带小猫", "带猫", "养猫"),
}
# 把“标准词 → 一组别名”翻转成“每个别名 → 标准词”，替换时只需一次字典查找。
_REPLACE = {word: key for key, words in _ALIASES.items() for word in words}
# 长词优先，避免“塑料杯”先截走“塑料杯子”的一部分。escape 让词中的特殊字符按字面匹配。
_ALIAS = re.compile("|".join(map(re.escape, sorted(_REPLACE, key=len, reverse=True))))
# 目标类问法可能没有具体商品。“想减肥”先查两种线索，下一轮再允许只看餐食或运动。
GOAL = re.compile(r"减肥|减脂|控制体重|瘦身|减重")
GOAL_CHOICE = re.compile(
    r"(?:那|我|还是|先|只|换成|换|更想|想|看看|找找|了解|找|看|选|个|点)*"
    r"(?:(?P<food>吃的|饮食|轻食|清淡餐食|清淡的|低脂餐|餐食)|"
    r"运动搭子|一起运动|散步搭子|运动的|运动|锻炼|健身)"
    r"(?:这个方向|方面|方向|吧|呢|呀|的)?"
)
# 除了提到运动，还要出现相约的证据。“我每天跑步”本身不能证明帖主正在找搭子。
LIGHT = re.compile(r"轻食|少油|清淡|低脂|低卡|减脂餐|蔬菜沙拉")
SPORT = re.compile(r"健走|跑步|夜跑|晨跑|慢跑|运动|散步|羽毛球|乒乓球|瑜伽|骑行")
INVITE = re.compile(r"组队|组局|开局|约局|凑一桌|结伴|搭子|约着|约[人伴]|找伴|邀约|招募|参加|招人|一起|约球|约跑|同行|"
                    rf"约(?=(?:周末|今天|明天)?(?:{SPORT.pattern}))")
# 房屋场景分开检查招租、求租和攻略，避免把“转租避坑指南”当成能联系的房源。
ROOM = re.compile(r"转租|出租|招租|找租客|寻租客|找房|租房|求租|租屋|承租|整租|合租")
WANT_HOUSING = re.compile(r"(?:想|需要|求|打算)(?:在.{1,6})?(?:整租|合租|租房)")
HOUSING_GUIDE = re.compile(r"指南|攻略|避坑|防骗|经验分享|小贴士")
# 菜谱和经验贴都可能出现菜名或器具名。需要区分“分享步骤”和“求教做法”这两种相反的角色。
RECIPE = re.compile(r"菜谱|食谱|做法|怎么做|制作步骤")
EXPERIENCE = re.compile(r"经验|心得|教程|攻略|照着做|(?:写过|分享过?).{0,12}(?:怎么|怎样|如何|步骤|方法)")
EXPERIENCE_OFFER = re.compile(r"经验|心得|教程|攻略|步骤|第一步|亲测|实测|分享.{0,10}方法|先.{1,30}再")
EXPERIENCE_DENIED = re.compile(r"(?:求|求教|请教|不提供|不分享|没有).{0,8}(?:经验|心得|教程|攻略|方法)")
# 新手找活动时需要检查帖主是否限制经验。借用时长则有专门的模式，避免把“借一天”当发布日期。
BEGINNER = re.compile(r"刚学|刚开始学|零基础|新手|初学")
EXPERT_ONLY = re.compile(r"仅限熟手|只收熟手|不带新手|谢绝新手|不收新手|(?<!不)需要基础")
BORROW_DURATION = re.compile(r"(?:用|借)(?:上|个)?(?:半|一|两|三|几|[0-9]+)(?:个?小时|天|晚上?|周|分钟)")
MAINTENANCE = re.compile(r"清洁|清理|清洗(?!衣机)|清|更换|换|拆装|拆卸|安装")
# 帖子出现“菜谱”只是一条线索，还要排除求教、拒绝分享，并寻找步骤或明确的分享表达。
RECIPE_REQUEST = re.compile(r"求教|请教|请问|求助|怎么做[?？]?$|求.{0,10}(?:做法|食谱|菜谱)")
RECIPE_DENIAL = re.compile(r"(?:不|没有|没)(?:会|想|能|方便)?(?:分享|提供|公开|教)|保密")
RECIPE_POST = re.compile(r"分享|教程|步骤|自制|家常做法|做法(?:如下|是)|(?:菜谱|食谱)\s*[:：]")
RECIPE_STEPS = re.compile(r"(?:先|再|然后|最后|第一步).{0,10}(?:拌|炒|蒸|煮|炖|焖|切|洗|烤|揉|腌|炸|焯|沥)")
# 用 SPACE 排除房屋查找里的非住宅。WANT 和 GIVE 分别描述发帖方在求什么、提供什么。
SPACE = re.compile(r"车位|停车|商铺|铺面|办公位|摊位|仓库|店面")
WANT = re.compile(r"求捐赠|求[购租借赠收]|求一|求个|求助|想收(?:个|一)?|想买|想借|上门收|有没有人(?:出|有)|"
                  r"谁有|收一(?:个|把|台|套|张|份)|寻找房源|想找房|有人(?:出|卖|转)吗")
GIVE = re.compile(r"转卖|转让|出让|出售|出租|转租|出手|闲置|赠送|出一|售|供应|招租|有需要|可自取|可借|可以借|可出借|可外借|送一|出借|短借|免费送|预订")
# 同一个物品可以出现在“我丢了”和“我捡到”两种帖子里。要结合发问者在找哪一方来判断。
FOUND = re.compile(r"捡到|拾到|拾得|寻失主|招领|找到失主")
LOST = re.compile(r"丢了|弄丢|遗失|丢失|不见了|寻物|丢的|丢过|找失物")
LOAN = re.compile(r"借用|借到|借一|借个|借把|借台|借出|短借|出借|借给|可以借|可借|愿意借|外借|只借|仅借")
# 把用户想买的动作、帖主愿意卖的证据和“只借不卖”的限制分开识别，后面逐项核对。
ITEM_TRADE = re.compile(r"二手|转让|转手|转卖|出让|想买|求购|求收|想收|(?:愿意|在|有人|邻居)出(?!借|租|售|过)")
ITEM_SALE = re.compile(r"转让|转手|转卖|出让|出手|低价出|便宜出|只出|出一|卖|售(?!后)")
SECONDHAND = re.compile(r"二手|闲置|成新|[0-9]+\s*(?:块|元)|自取|赠送|免费送")
NOT_FOR_SALE = re.compile(r"只借|仅借|不(?:再|想|会|可|能)?(?:转让|转手|转卖|出让)|只(?:供|能)?外借")
# 同样是“买”，找拼单、找二手转让和找可借用品需要的证据各不相同。
POOL = re.compile(r"拼单|团购|拼团|组团|凑单|拼一[份单]|一起买|开团")
REPAIR = re.compile(r"维修|修理|修好|修车|修(?=自行车|电器|水管|空调|电脑|水龙头)")
# 有些帖子尚未改成关闭状态，正文已经写明“已卖出”。当前可用性还要结合这些结束语判断。
RETIRED = re.compile(r"已(?:经)?(?:租出|转租出|转让|结束|送出|售罄|卖出|出完|借出)|不再(?:卖|出租|转租)|停止招募")
NEGATIVE_SALE = re.compile(r"不(?:出(?!借)|卖|售|转租)|没有.{0,4}卖|只分享|求做法|菜谱|做法分享")
NEGATIVE_LOAN = re.compile(r"(?:不|谢绝)(?:外借|出借|借)|只售|只卖")
# META 区分“谁有电钻”和“谁在求借电钻”。前者匹配能提供的邻居，后者匹配正在寻找的邻居。
META = re.compile(r"(?:谁|哪位|有人|有(?:没有)?(?:邻居|住户))(?:在|会|想要)?(?:想(?:买|租|借(?!给))|"
                  r"求(?:购|借|租|收)|想收|想?找房|需要|缺)|求购帖|求借帖|求租帖")
# 免费赠送要区分谁想领取、谁愿意送、是否附带购买条件。“满额才送”不等于无条件赠送。
GIFT_SEEKER = re.compile(r"求赠|求捐赠|求免费(?:送|领)|(?:希望|想要|想)(?:获赠|受赠|免费领)|有谁(?:愿意|能)送")
GIFT = re.compile(r"求赠|求捐赠|可(?:以)?送(?!货|餐|达|修)|愿意送|赠送|免费(?:送|领|赠)|白送|无偿(?:送|给|赠)|捐赠|送给|有(?:没有)?(?:人|邻居)送")
OFFERED_GIFT = re.compile(r"赠送|^(?:搬家|闲置)?送(?!货|餐|达|修|检)|送(?:给|人|出|一)|"
                          r"免费(?:送(?!货|餐|达|修)|赠|自取|领取|来拿)|白送|无偿(?:给|赠|送)|捐赠|自取送|可以送(?!货|餐|达|修)")
GIFT_WITHHELD = re.compile(r"不(?:再|打算|能|可)?(?:免费送|赠送|送人|送给)|只卖不送|"
                           r"买.{1,12}(?:附赠|赠送|才送)|满.{1,5}(?:元|件)(?:才)?(?:送|赠)")
# 活动关键词也会在“哪里有活动”里出现。结合邀约、满员、取消等信息判断是否真的可以参加。
EVENT_INQUIRY = re.compile(r"求教|求助|请教|打听|请问|哪里有|哪儿有|有没有.{0,8}(?:活动|组局|组队)|"
                           r"(?:谁|有人).{0,3}(?:组局|组队|约局|在玩).{0,3}[？?吗]|想(?:报名|参加|加入)|不会玩")
EVENT_DENIAL = re.compile(r"(?:不再|没有|不|未)(?:组织|组队|组局|约人|招人|招募|开局)|已(?:经)?(?:满员|散场|取消)")
EVENT_OFFER = re.compile(r"邀(?:请|约)|欢迎(?:报名|加入|参加|新手)|招募|还差.{0,3}[位人个]|(?:我|我们)来组局|一起凑一桌")
ASK_LOSER = re.compile(r"谁.{0,3}丢|找失主|寻失主|有人丢|哪位.{0,3}丢")
# 房源条件带有肯定或否定方向。问“能养猫”时，帖子里的“不能养猫”应当被排除。
HOUSE_FEATURE = re.compile(r"车位|阳台|养宠物|养猫|养狗|电梯|独卫|独立卫浴|采光|朝南|朝北|朝东|"
                           r"朝西|整租|合租|主卧|次卧|地铁|短租|长租|[一二两三四五1-5](?:居室|室(?:[一二两三1-3]厅)?|房)")
NEGATED_FEATURE = re.compile(r"(?:没有|没带|不带|不含|无|不允许|不接受|不能|不可|禁止|不支持)$")
SELL = re.compile(r"谁有|谁手里有|有闲置|有没有.{0,12}(?:闲置|转让|多余)|卖过|卖|售|转让|供应|闲置|转租|借")
# 此处用模式识别可能包含联系方式、具体住址等信息的文字。它只作为额外过滤，读取权限仍由上游控制。
PRIVATE = re.compile(r"\d{7,}|(?:\d[ -]?){7,}|[\w.+-]+@[\w.-]+\.[a-z]{2,}|https?://|www\.|"
                     r"微信|手机号|电话号码|门牌|住址|家住|住在|房号|详细地址|联系电话|二维码|"
                     r"加(?:我)?[v微]|(?:vx|wx|QQ|电话|地址)\s*[:：]|"
                     r"[\w一二三四五六七八九十]+(?:号楼|栋|幢|单元)|\d{2,}[号室]|(?:路|街|巷|弄)\s*\d+",
                     re.I)
# WORDS 提取连续汉字或英文数字串。后面的 FILLER 去掉口头语和动作，突出真正要找的东西。
WORDS = re.compile(r"[\u3400-\u9fff]+|[a-z0-9]+")
# Remove speech acts, time spans and category words to score the requested object.
FILLER = re.compile(r"能不能|有没有人|有没有|有没|有没有在|过去|这几天|有邻居|邻居们?|社区里|小区里?|"
                    r"朋友|想知道|请问|请帮我|问一下|还有|有谁|谁手里有|手里|有人|人有|哪位|求问|最近|"
                    r"在找房|房源|找房|出租|转租|求租|租房|有没有|闲置|二手|转让|转卖|出售|卖过|供应过|"
                    r"自提|自取|卖|店家|摊主|帮忙|附近|打孔用|方便|弄丢|我的|想借|能借到|借到|借用|借个|"
                    r"丢了|掉了|捡到|拾到|拾得|招领|活动|门口|组织|找人|组团买|团购|拼单|开团|参加|"
                    r"可不可以|谁有|分享|发过|发帖|发布|帖子|想买|求购|求借|借|帮|麻烦|可以|"
                    r"想|我|一[个把台张]|有|在|要|的|过|谁|找|人|了|没|能|和|吗|呢|啊|吧|么|个|点")


# NFKC 统一全角和半角等兼容写法，lower 统一英文大小写，最后用回调将每个别名换成标准词。
def _norm(text):
    return _ALIAS.sub(lambda match: _REPLACE[match.group()], unicodedata.normalize("NFKC", text).lower())


# 闲置栏目筛选与定向查帖共用物品词表。只允许已知的公开物品名进入下一轮对话。
SMALL_APPLIANCES = (r"电饭[锅煲]|电磁炉|空气炸锅|微波炉|烤箱|电水壶|电热水壶|电风扇|电扇|"
                    r"台灯|落地灯|吹风机|电吹风|破壁机|榨汁机|豆浆机|咖啡机|吸尘器|加湿器|扫地机器人")
APPLIANCES = rf"{SMALL_APPLIANCES}|洗衣机|烘干机|冰箱|冰柜|空调|电视机?|净水器|洗碗机|油烟机|空气净化器"
FURNITURE = r"书桌|书架|书柜|床头柜|衣柜|鞋柜|沙发|换鞋凳|茶几|餐桌|餐椅|折叠桌|折叠椅|藤编椅|置物架|双人床|单人床"
DIGITAL_ITEMS = r"手机|耳机|相机|电脑|平板|显示器|音箱|游戏机|投影仪|键盘|鼠标"
GROCERIES = r"牛奶|蓝莓|香蕉|鸡蛋|纸巾|猫粮|水果|酸奶|面包|咖啡|坚果|牛肉|苹果|草莓"


# Only public categories and catalog nouns may survive as a follow-up subject.
# Retrieval itself also supports unseen objects; an unknown noun is never saved verbatim.
# 只给下一轮保留白名单里的公共名词。当前搜索可以查新词，但不能把未知的整段原话直接写进会话。
_MEMORY_OBJECT = re.compile(
    r"(?:(?:番茄|西红柿|土豆|青椒|咖喱|清炖|红烧|清炒|香菇|葱香|双菇|广式|隆江|焖|葱爆|蒜香|香煎|清蒸|"
    r"折叠|便携|迷你|实木|一次性|透明|带盖|小|大|儿童|厨房))*"
    r"(?:"
    r"早午餐|早餐|夜宵|下午茶|猪脚饭|盖浇饭|牛腩饭|牛柳|鸡柳|鱼片|鸡翅|豆腐|排骨|小笼包|塑料杯|玻璃杯|纸杯|钥匙|门禁卡|公交卡|耳机|雨伞|行李箱|"
    r"(?:扭力|扭矩|力矩|活动|梅花|套筒|内六角)?扳手|(?:萝卜丝|南瓜|葱油|土豆|鸡蛋|韭菜|红豆|玉米)饼|"
    r"编织|钩针|书法|观鸟|骑行|口琴|瑜伽|乒乓球|"
    r"(?:洗衣机|净水器|空气净化器|空调|冰箱|油烟机)(?:滤网|滤芯|排水管|密封圈|过滤器)?|"
    rf"{APPLIANCES}|{FURNITURE}|{DIGITAL_ITEMS}|{GROCERIES}|"
    r"自行车|电钻|梯子|婴儿车|露营椅|羽毛球|跑步|散步|运动|"
    r"车位|绘本|玩具|图书|蔬菜沙拉|沙拉|红糖馒头|馒头|蒸鱼)"
)


# post_subject 只决定“下一轮能记住什么”。没有安全主题也可以完成本轮查询。
def post_subject(question):
    """Return a bounded, nonidentifying search topic for a date-only follow-up."""
    # 只要出现疑似私人信息就不生成可复用主题。调用方会用空标记提醒下一轮在必要时澄清。
    if not isinstance(question, str) or PRIVATE.search(question):
        return None
    query = _norm(question)
    # 减脂问题只记方向和时间。用已有分类重新构造短句，避免把其他个人描述也保存下来。
    if GOAL.search(query):
        when = SPAN.search(query)
        time_prefix = when.group() if when else ""
        choice = re.search(r"只找(?:清淡餐食|运动搭子)", query)
        return time_prefix + ("减脂" + choice.group() if choice else "找轻食或运动搭子减脂")
    # 房源主题要同时保留求租或转租的方向以及条件是否被否定，例如“有人转租，不能养猫”。
    if ROOM.search(query):
        action = "有人在找房" if META.search(query) else "有人转租"
        features = [("" if positive else "不能") + name for name, positive in _house_features(query).items()]
        subject = "，".join([action, *features])
        # issubset 检查原问题中的对象词是否都能由新主题表达。丢掉关键限制时，宁可不沿用。
        if not _object_terms(query).issubset(_object_terms(subject)):
            return None
        return ("历史" if is_historical_question(query) else "") + subject
    # 普通物品只允许保留匹配到的名词。还有其他对象或限定词无法表达时返回 None，避免下轮扩大检索范围。
    hit = _MEMORY_OBJECT.search(query)
    if not hit or not _object_terms(query).issubset(_grams(hit.group())):
        return None
    noun = hit.group()
    # 以下按意图拼回最短的可用问题。只记“猪脚饭”还不够，查做法与查历史出售需要走不同分支。
    prefix = "历史" if is_historical_question(query) else ""
    if RECIPE.search(query):
        return prefix + noun + "做法"
    # 失物要保留找哪一方。“谁丢了”找失主。询问自己丢的东西有没有人捡到则找招领帖。
    if LOST.search(query) or FOUND.search(query):
        return prefix + ("有人丢了" if ASK_LOSER.search(query) else "捡到") + noun
    if META.search(query):
        return prefix + ("有人求借" if "借" in query else "有人求购") + noun
    if GIFT.search(query):
        return prefix + "赠送" + noun
    # 拼单、经验、活动和维修各保留能区分任务的动作。有些意图还需要“新手”等限制词。
    if POOL.search(query):
        return noun + "拼单"
    if EXPERIENCE.search(query):
        action = MAINTENANCE.search(query)
        return prefix + (action.group() if action else "") + noun + "经验"
    if INVITE.search(query):
        return prefix + ("新手" if BEGINNER.search(query) else "") + "一起" + noun
    if REPAIR.search(query):
        return "维修" + noun
    # 借用保留时长。否则“昨天的呢”可能把“借一晚”缩成“借用”，误选只在白天出借的帖子。
    if "借" in query:
        duration = BORROW_DURATION.search(query)
        return prefix + "借用" + noun + (duration.group() if duration else "")
    if ITEM_TRADE.search(query):
        return prefix + "转让" + noun
    if re.search(r"卖|售|供应|出过", query):
        return ("卖过" if is_historical_question(question) else "出售") + noun
    return "闲置" + noun if "闲置" in query else noun


# 这里把词转换成用于比较的集合。比如“塑料杯”切成“塑料”和“料杯”，重复出现只算一次。
def _grams(text):
    # 以“猪脚饭”为例，第一个切片 word[0:2] 是“猪脚”，第二个 word[1:3] 是“脚饭”。
    terms = set()
    for word in WORDS.findall(text):
        # 英文数字串和单字直接保留。连续汉字用宽度为 2 的窗口每次向右移动一个字。
        if word.isascii() or len(word) < 2:
            terms.add(word)
        else:
            terms.update(word[i:i+2] for i in range(len(word)-1))
    return terms


# 目标是把“过去十天有没有人卖过猪脚饭”缩成可比较的对象词。时间和供需动作另有规则核对。
def _object_terms(query):
    # Remove the requested action separately from the object; otherwise cross-word
    # bigrams like “买燕” work accidentally only when a listing repeats the question.
    # 用空格替换被删的内容，避免原本隔开的两个字意外拼成新词。
    core = SPAN.sub(" ", query).replace("历史", " ")
    # 正则替换中的反向引用保留捕获到的餐次。给口语里的“早餐帖”去掉“帖”，保留“早餐”。
    core = re.sub(r"(早餐|下午茶|夜宵)帖(?!子)", r"\1 ", core)
    core = ASK_LOSER.sub(" ", GIFT.sub(" ", META.sub(" ", core)))
    if ITEM_TRADE.search(query):
        core = ITEM_TRADE.sub(" ", core)
    # 分场景清理高频动作。赠送去掉“多余”，租房去掉“房源”，保留物品或房屋特征用于匹配。
    if GIFT.search(query):
        core = re.sub(r"住户|多出来|多余|空余|看看|(?:搬家|打包)用[，,]|免费", " ", core)
    if ROOM.search(query):
        core = re.sub(r"房源|房屋|房东|房子|房间|租户|租客|哪家|看看|现在|可以|带", " ", ROOM.sub(" ", core))
    # 先去“借一天”这类时长，再去借用动作。时长是否符合，由后面的供需条件单独处理。
    if LOAN.search(query) or "借" in query:
        core = BORROW_DURATION.sub(" ", core).replace("院里", " ")
        core = LOAN.sub(" ", core).replace("愿意", " ")
    # 询问菜谱或活动时主要比较菜名、运动项目。语气词已完成意图判断，不需要再参与对象打分。
    if RECIPE.search(query):
        core = re.sub(r"大家|搜搜|看看|想搜|搜|分享|介绍", " ", RECIPE.sub(" ", core))
    if INVITE.search(query):
        core = BEGINNER.sub(" ", INVITE.sub(" ", core)).replace("打", " ")
    # 维修经验里的设备、动作和部件可能换序。把“洗衣机”和“滤网”分开，可以避免依赖它们恰好相邻。
    if EXPERIENCE.search(query):
        core = re.sub(r"照着做|经验|心得|教程|攻略|自己|怎么|怎样|如何|步骤|方法|记得|写过|找给我看|想看|翻出来|找找|原文|原帖", " ", core)
        # Separate the operation and the part from the appliance. Word order
        # varies between requests (“清洗衣机滤网”) and posts (“洗衣机清滤网”).
        core = MAINTENANCE.sub(" ", core)
        # (?=...) 是前瞻，只定位部件开始的位置。替换时在前面插入空格，部件名称本身仍然保留。
        core = re.sub(r"(?=滤网|滤芯|排水管|密封圈|过滤器)", " ", core)
    if POOL.search(query):
        core = POOL.sub(" ", core).replace("买", " ")
    # 最后统一移除通用填充词，只保留长度至少为 2 的检索单元，减少单字巧合造成的误命中。
    core = REPAIR.sub(" ", FILLER.sub(" ", core))
    return {t for t in _grams(core) if len(t) >= 2}


# 把后端带时区的发布时间换算到上海的日历日期。缺少时区或无法解析就返回 None，后续跳过这条记录。
def _published(instant):
    if not isinstance(instant, str):
        return None
    try:
        # 例如 UTC 的 15 日 17:00 已经是上海的 16 日 01:00。直接取时间戳前十位会把它算错一天。
        stamp = datetime.fromisoformat(instant.replace("Z", "+00:00"))
        return stamp.astimezone(SHANGHAI).date() if stamp.tzinfo else None
    except (TypeError, ValueError, OverflowError):
        return None


# 判定活动仍在邀人。明确写“已满员”时直接排除。仅询问活动去处也不足以构成邀约。
def _active_invitation(title, body):
    full = title + " " + body
    if EVENT_DENIAL.search(full):
        return False
    if EVENT_INQUIRY.search(full) and not EVENT_OFFER.search(full):
        return False
    return INVITE.search(full) is not None


# 供需方向检查。先问这篇帖子能不能作为答案，再去算文字相似度。返回 False 会使候选直接被跳过。
def _role_supported(query, title, body, category, historical):
    full = title + " " + body
    # 标题通常更能说明发帖目的。例如标题“出售电钻”，正文提到“想买的人自取”，仍可能是供应帖。
    wanted = bool(WANT.search(title) or (WANT.search(body) and not GIVE.search(title)))
    # 当前查询排除已结束的供给。历史查询保留曾经出现的记录，但不据此承诺现在还能买到。
    if not historical and RETIRED.search(full):
        return False
    # 房源检索先区分用户在找求租者还是房源，再处理车位、附带设施和经验文章。
    if ROOM.search(query):
        seeking_tenant_post = bool(META.search(query))
        # 只切一次标题，取“带”“附带”等词之前的主体。例如“两房转租带车位”的主体是房子，车位是附带条件。
        primary_subject = re.split(r"(?:附带|含有|自带|配有|附赠|带有|赠送|带|含)", title, maxsplit=1)[0]
        if SPACE.search(query) is None and SPACE.search(primary_subject):
            return False
        wanted = wanted or bool(WANT_HOUSING.search(title))
        if HOUSING_GUIDE.search(title):
            return False
        # 如果找的是求租帖，要求帖主确实在求房。找房源则要求有供给描述，同时排除否定出售或出租的说法。
        if seeking_tenant_post:
            return wanted and bool(ROOM.search(full))
        return not wanted and re.search(r"转租|出租|招租|合租|整租", full) is not None and not NEGATIVE_SALE.search(full)
    # 找做法时排除求菜谱的标题和拒绝公开的内容，要求帖子给出步骤或有明确的分享信号。
    if RECIPE.search(query):
        if RECIPE_REQUEST.search(title) or RECIPE_DENIAL.search(full):
            return False
        return bool(RECIPE_STEPS.search(body) or (RECIPE.search(full) and RECIPE_POST.search(full)))
    # 比较实践经验时也要对上动作。统一“清洗”“清理”和“更换”的常见词根，降低措辞差异的影响。
    if EXPERIENCE.search(query):
        action = MAINTENANCE.search(query)
        if action:
            verb = action.group()
            if verb.startswith("清"):
                verb = "清"
            elif verb == "更换":
                verb = "换"
            if verb not in full:
                return False
        return bool(EXPERIENCE_OFFER.search(full) and not EXPERIENCE_DENIED.search(full)
                    and not wanted and not RECIPE_REQUEST.search(title))
    # 查询“丢了门禁卡，有人捡到吗”时找招领。反过来问“谁丢了门禁卡”时找失物帖。
    if LOST.search(query) or FOUND.search(query):
        asks_for_finder = not ASK_LOSER.search(query)
        if asks_for_finder:
            return bool(FOUND.search(title) or (FOUND.search(body) and not LOST.search(title)))
        return bool(LOST.search(title))
    # 问“谁在求赠”时找领取方。问“谁愿意送”时排除求赠、只卖不送、附条件赠送等情况。
    if GIFT.search(query):
        recipient = bool(GIFT_SEEKER.search(title) or (GIFT_SEEKER.search(body) and not OFFERED_GIFT.search(title)))
        if META.search(query) or re.search(r"(?:谁|有人|邻居|住户).{0,4}求(?:赠|捐赠)", query):
            return recipient
        return not (wanted or recipient or GIFT_WITHHELD.search(full)) and bool(OFFERED_GIFT.search(full))
    # 更一般的反向查找可以直接按 wanted 判断。正常找卖家或出借人的查询则排除求购者。
    if META.search(query):
        return wanted
    if wanted and (SELL.search(query) or LOAN.search(query) or REPAIR.search(query)):
        return False
    # 时间条件也会影响能否出借。例如要借一晚，写明“不能过夜”的帖子即使物品相同也得排除。
    if LOAN.search(query) or "借" in query:
        if re.search(r"(?:用|借).{0,3}晚", query) and re.search(r"仅限白天|只借白天|不能过夜|不借过夜", full):
            return False
        return bool(LOAN.search(full) and not NEGATIVE_LOAN.search(full))
    if REPAIR.search(query):
        return bool(REPAIR.search(full) and not wanted)
    # 拼单既可以由栏目提供线索，也可以由正文说明。活动则要额外检查邀约与新手限制。
    if POOL.search(query):
        return category == "sams" or bool(POOL.search(full))
    if INVITE.search(query):
        return _active_invitation(title, body) and not (BEGINNER.search(query) and EXPERT_ONLY.search(full))
    # A post that only lends an item does not establish that it can be bought.
    # Explicit both-for-sale-and-loan offers can answer either direction.
    # “电钻可借”不能证明可以买到。明确愿意转让时可以保留，只有借用、教程、维修等描述时排除。
    if category == "idle" and (ITEM_TRADE.search(query) or re.search(r"卖|售|出过|闲置", query)):
        if wanted or NOT_FOR_SALE.search(full) or NEGATIVE_SALE.search(full):
            return False
        if ITEM_SALE.search(full):
            return True
        if LOAN.search(full) or RECIPE.search(title) or EXPERIENCE.search(full) or REPAIR.search(title):
            return False
        return bool("闲置" in query or ITEM_TRADE.search(query) or SECONDHAND.search(full))
    # 查出售要区分“卖过这道饭”和“分享过这道饭的做法”，同名并不能证明发生过出售。
    if re.search(r"卖|售|供应|出过", query):
        return (category == "meal" or bool(GIVE.search(full))) and not NEGATIVE_SALE.search(full)
    if ITEM_TRADE.search(query) or re.search(r"闲置|谁手里有", query):
        return category == "idle" and not wanted
    # 没有适用的专门条件时先通过方向检查，还要继续做后面的对象匹配和排序。
    return True


# 按句末标点拆开正文。任何一句命中隐私模式就舍弃整句，避免只删掉号码却留下周围的地址信息。
def _public_clauses(body):
    # Keep a contiguous public excerpt. Omit complete clauses containing personal contacts
    # or private addresses instead of exposing these fields in an automatically quoted reply.
    return [c.strip() for c in re.split(r"[。！？!?；;\n]+", body) if c.strip() and not PRIVATE.search(c)]

# 接下来几组规则用于处理字面相似、实际条件相反的情况，比如否认供应、颜色不同、只卖配件等。
DENIAL = re.compile(r"没有(?:在卖|出售|供应|提供|做)?|不再(?:供应|出售|转租|出借)|"
                    r"(?:暂时不|暂不|不)(?:供应|出售|转租|出借|提供|卖|做)")
COLOUR = re.compile(r"(?:酒红|玫红|橙|红|黄|绿|青|蓝|紫|粉|黑|白|灰|棕|褐|米白|咖啡)色")
ACCESSORY = re.compile(r"收纳袋|包装袋|保护套|保护壳|配件|替换芯|替换头|备用罩|"
                       r"(?:杯|锅|壶|瓶|镜头|电池)盖|内胆|底座|刀片|过滤芯|滤芯|电源线|充电线|遥控器|密封圈")
BUNDLED = re.compile(r"附送|附赠|另送|加赠|随附|附带|自带|配有|(?:含|带)(?:一个|原装)?$")
SPLIT_SALE = re.compile(r"(?:可|能|愿意)(?:以)?(?:单[卖出购]|分开(?:卖|出)|拆卖)")
AMENITY_DENIAL = re.compile(r"(?:不接受|不允许|禁止|不支持|不能|没有|不带|不含)([\u3400-\u9fff]{2,8})")


# 注意这个函数的返回方向。True 表示物品与配件的出售关系不对，主循环会跳过这篇帖子。
def _accessory_listing(query, title, body):
    """Distinguish a listed component from a complete item sold with an extra."""
    if not (SELL.search(query) or WANT.search(query) or GIFT.search(query)
            or re.search(r"想买|有(?:没有)?闲置|谁出", query)):
        return False
    # 分清用户点名要的配件、标题里列出的配件，以及标题中只随主物附送的配件。
    requested = {m.group() for m in ACCESSORY.finditer(query)
                 if not BUNDLED.search(query[:m.start()])}
    listed = list(ACCESSORY.finditer(title))
    bundled = {m.group() for m in listed if BUNDLED.search(title[:m.start()])}
    # 集合差集去掉“附带”的部分。比如卖锅附带锅盖和单卖锅盖，对想买锅盖的人意义不同。
    parts = {m.group() for m in listed} - bundled
    separate = bool(SPLIT_SALE.search(title + "。" + body))
    # 寻找配件时，若它只是赠品，还要有可拆卖的说明。& 取两组名称共有的部分，<= 检查是否全部包含。
    if requested:
        # A whole-item offer that mentions its component is not an offer for
        # the component alone unless the owner explicitly permits splitting.
        if listed:
            return not (requested & parts or (separate and requested & bundled))
        return not (separate and requested <= set(ACCESSORY.findall(body)))
    # 没有提出配件需求时，如果标题主要是在卖配件，就不能把它当作一整件物品推荐。
    return bool(parts)


# 先逐项检查房源条件。帖子没有说明该条件或肯定、否定方向不一致时，都无法证明满足要求。
def _opposite_amenity(query, evidence, terms):
    asserted = _house_features(evidence)
    if any(asserted.get(name) != positive for name, positive in _house_features(query).items()):
        return True
    # 再检查更长的否定短语，避免把“不允许养宠物”里的“养宠物”看成已满足的设施或政策。
    for match in AMENITY_DENIAL.finditer(evidence):
        denied = match[1]
        if denied in query and match[0] not in query and _grams(denied) & terms:
            return True
    return False


# 以特征名为键、是否肯定为值。例如“带阳台，不能养猫”会分别得到 True 和 False。
def _house_features(text):
    return {match[0]: not NEGATED_FEATURE.search(text[:match.start()])
            for match in HOUSE_FEATURE.finditer(text)}


# 逐小句检查否定词后是否覆盖目标词组。把否定限定在小句内，可减少前一句否定影响后一句的情况。
def _denies_requested_object(text, terms):
    for clause in re.split(r"[,，。；;！？!?\n]", text):
        denial = DENIAL.search(clause)
        if denial and terms and terms <= _grams(clause[denial.end():]):
            return True
    return False


# 在可公开的完整片段中选与问题重合词最多的一句，最多 100 字。没有合适的公开片段时用标题。
def _quote(body, title, terms):
    return max(_public_clauses(body), key=lambda c: len(terms & _grams(_norm(c))), default=title)[:100]


# 检索主入口。rows 是本轮可见的帖子，today 是测试可指定的日期，complete 标明上游是否拿到了全部结果。
def answer_posts(question, rows, *, today=None, complete=True):
    # 第一步，解析问题。先用原话算日期和历史范围，再用规范化文本决定目标、类别和检索词。
    today = today or datetime.now(SHANGHAI).date()
    start, end = post_window(question, today)
    historical = is_historical_question(question)
    query = _norm(question)
    # “想减肥”可以看清淡餐食和运动邀约。用户选定某一方向后，下面就只放行对应类别的证据。
    goal = bool(GOAL.search(query))
    food_only = goal and "只找清淡餐食" in query
    sport_only = goal and "只找运动搭子" in query
    # “最近有人转租吗”可能没说具体物品。保留类别标记，后面才能区分合理的宽泛查询和完全不相关的帖子。
    category_only = bool(ROOM.search(query) or POOL.search(query) or RECIPE.search(query))
    sports_partner = not goal and bool(SPORT.search(query) and INVITE.search(query))
    terms = _object_terms(query)
    # “谁想借”和“我想借”方向相反。先排除反向查找、租房和失物，再识别实际借用需求。
    # 这里可以打断点。问“有没有人有闲置塑料杯”时，terms 应当只剩“塑料”和“料杯”，供需方向在别处核对。
    loan = None if META.search(query) or ROOM.search(query) or FOUND.search(query) or LOST.search(query) else loan_request(query)
    candidates = []
    # 第二步，逐篇过滤。每个 continue 都只跳过当前帖子，下一篇仍会从头检查。
    for row in rows:
        title, body = row.get("title"), row.get("body") or ""
        # 缺少原帖编号就无法回到来源。标题会原样展示，发现可疑联系方式时直接排除整条。
        if not row.get("postId") or not isinstance(title, str) or not title.strip() or PRIVATE.search(title):
            continue
        # 仅历史问法允许 closed。其他状态即使文字完全相同，也不能被这个函数选作证据。
        if not isinstance(body, str) or row.get("state") not in ({"open", "closed"} if historical else {"open"}):
            continue
        # 这里比较 createdAt 对应的发帖日期。下方判断“今天能吃什么”才会额外看 serviceDate 供餐日期。
        day = _published(row.get("createdAt"))
        if day is None or day > end or (start and day < start):
            continue
        category = row.get("category")
        # t 和 b 是用于比较的规范化标题与公开正文。保留原 row 以便最后引用原文，不把改写后的词当原话。
        t, b = _norm(title[:160]), _norm(" ".join(_public_clauses(body)))
        # 颜色、整件或配件、住房设施都属于明确限制，不能用更高的相似度抵消。
        if any(colour not in t + b for colour in COLOUR.findall(query)):
            continue
        if _accessory_listing(query, t, b):
            continue
        if ROOM.search(query) and _opposite_amenity(query, t + "。" + b, terms):
            continue
        # 否定判断检查标题与完整正文，以免“没有出售”被忽略。可展示的摘录仍只能从公开片段挑选。
        if _denies_requested_object(_norm(title + "。" + body), terms):
            continue
        if not _role_supported(query, t, b, category, historical):
            continue
        # 借用检查返回两个布尔值。eligible 决定有没有资格留下，matched_loan 表示标题是否支持等价物品名。
        matched_loan = False
        if loan and category == "idle":
            eligible, matched_loan = loan_evidence(loan, t, b)
            if not eligible:
                continue
        # 清淡餐食要有餐食类别和描述证据。“今天”还要求供餐日吻合，不能仅凭发布日推断当天有饭。
        meal_clue = not sport_only and category == "meal" and LIGHT.search(t + b)
        if "今天" in query and row.get("serviceDate") != today.isoformat():
            meal_clue = False
        # 运动方向需要真实邀约。若点名“羽毛球”，泛泛提到“运动”或约跑步都不能单独满足这个条件。
        activity_clue = not food_only and SPORT.search(t + b) and _active_invitation(t, b)
        if sports_partner:
            specific = [s for s in SPORT.findall(query) if s != "运动"]
            if not (_active_invitation(t, b) and SPORT.search(t + b) and
                    (not specific or any(s in t + b for s in specific))):
                continue
        if goal and not (meal_clue or activity_clue):
            continue
        # 暂存原帖、日期、标题词、正文词和借用匹配标志。先收齐候选，下一步才能知道哪些词比较稀有。
        candidates.append((row, day, _grams(t), _grams(b), matched_loan))
    # 第三步，给词分配权重。t | b 合并同一帖里的词，再与问题取交集。每篇对每个词最多计一次。
    doc_freq = Counter(term for _, _, t, b, _ in candidates for term in (t | b) & terms)
    # 例如 3 篇候选中全部都有的词得 1 分，只有 1 篇提到的词得 1 + ln(2)。加 1 也能避免除以零。
    weights = {term: 1 + math.log((1 + len(candidates)) / (1 + doc_freq[term])) for term in terms}
    ranked = []
    for row, day, title_terms, body_terms, matched_loan in candidates:
        # & 是交集，| 是并集。问“塑料杯”有两个双字词，若只命中“料杯”，覆盖率就是 1/2。
        overlap = terms & (title_terms | body_terms)
        coverage = len(overlap) / len(terms) if terms else 0.0
        # A category match alone cannot make a paper cup answer a plastic-cup request.
        # 目标型、运动邀约和无具体对象的类别查询已做过专门检查，给相同基础分，后面按日期等条件排序。
        if goal or sports_partner or (category_only and not terms):
            score = 1.0
        # 一般要求覆盖率至少 75%。放宽到 50% 时还要检查命中词包含的字符集合与所有查询词一致。
        elif not overlap or (coverage < .75 and not (
                coverage >= .5 and set("".join(overlap)) == set("".join(terms)))):
            # 低覆盖时只有获得额外物品名证据的借用帖可以继续，用较低的固定分参与排序。
            if not matched_loan:
                continue
            # A title-grounded equivalent is a secondary route after exact lexical matching.
            score = .8
        else:
            # 标题命中乘 1.5，加权求和后除以查询词总权重。结果可能大于 1，它表示排序分数，不能当成概率。
            score = sum(weights[t] * (1.5 if t in title_terms else 1) for t in overlap) / sum(weights.values())
        ranked.append((score, day, str(row["postId"]), row))
    # 排序先看分数从高到低，再看日期从新到旧，最后用字符串编号保证同分同日结果顺序稳定。
    ranked.sort(key=lambda item: (-item[0], -item[1].toordinal(), item[2]))
    refs = []
    service_days = {}
    seen = set()
    # 第四步，按排序逐个生成引用。同一个 postId 只留第一次出现的结果，最多给住户三条不同原帖。
    for _, day, post_id, row in ranked:
        if post_id in seen:
            continue
        title = row["title"].strip()[:160]
        # 引用保留原帖编号、标题、发布时间以及公开摘录，客户端可以据此打开详情并重新检查访问权限。
        refs.append({"postId": post_id, "title": title, "createdAt": row["createdAt"],
                     "quote": _quote(row.get("body") or "", title, terms)})
        # 供餐日另存，历史问答里可以同时说明哪天发的帖子、哪天供餐，避免把两种日期混用。
        if row.get("category") == "meal" and row.get("serviceDate"):
            service_days[post_id] = row["serviceDate"]
        seen.add(post_id)
        if len(refs) == 3:
            break
    # 第五步，组织住户读到的文字。只有一个自然日时直接写日期，多天则给出包含首尾的范围。
    period = ""
    if start:
        if start == end:
            period = "今天发布的" if start == today else f"{start.isoformat()} 发布的"
        else:
            period = f"{start.isoformat()} 至 {end.isoformat()} 发布的"
    # 空结果要说明查找的范围和条件。只能说本次没有找到匹配原帖，不能推断整个小区从没人提供过。
    if not refs:
        where = f"我查了本小区{period}帖子" if period else "我查了本小区目前可见的帖子"
        subject = post_subject(question)
        obj = _MEMORY_OBJECT.search(subject or "")
        # 目标类查询没命中时给一个可继续追问的方向。refine_post_question 会处理下一句“运动搭子”或“吃的”。
        if food_only:
            msg = f"{where}，没找到明确写着轻食、少油或清淡的供餐帖。要看看运动搭子吗？"
        elif sport_only:
            msg = f"{where}，没找到邻居发的运动邀约。也可以换个方向，看看清淡餐食。"
        elif goal:
            msg = f"{where}，还没找到明确提到清淡餐食或相约运动的线索。你今天更想看看吃的，还是找个运动搭子？"
        # 房源查询保留求租或转租的方向和具体限制，让住户知道本次为什么可能没有匹配结果。
        elif ROOM.search(query):
            target = "车位" if "车位" in query else "房屋"
            kind = "求租" if META.search(query) else "转租"
            requirements = "、".join(("" if positive else "不") + feature
                                    for feature, positive in _house_features(query).items() if feature != "车位")
            narrow = f"写明「{requirements}」的" if requirements else ""
            msg = f"{where}，还没找到{narrow}{target}{kind}帖。"
        elif RECIPE.search(query):
            dish = f"「{obj.group()}」" if obj else ""
            msg = f"{where}，还没找到邻居分享{dish}做法的帖子。"
        # 有可识别的物品时，带上物品名和扩大日期的建议。无法安全重建主题时采用通用说明。
        elif obj and historical and re.search(r"卖|供应|售", query):
            msg = f"{where}，没找到有人发布出售「{obj.group()}」的记录。要不要把时间再往前看？"
        elif obj:
            msg = f"{where}，还没找到符合你条件的「{obj.group()}」帖子。"
        else:
            msg = f"{where}，还没找到能回答这件事的原帖。"
        # complete=False 表示看过的记录不全。即使没有结果也要说明限制，同时返回空引用列表。
        if not complete:
            msg += "这次只查到了部分帖子。"
        return msg, []
    # 有命中则按查询类型写引导语，再把每条引用转换成便于阅读的一行。
    lead = POST_LEAD
    if goal:
        direction = "清淡餐食" if food_only else ("运动搭子" if sport_only else "清淡餐食或运动搭子")
        lead = f"想找{direction}的话，可以先看看这些帖子。"
    if historical and re.search(r"卖|售|供应", query):
        lead = "有邻居发过相关的出售帖。"
    entries = []
    # 文本和可点击的引用使用相同的 refs，避免气泡中提到的帖子与卡片对应不上。
    for ref in refs:
        published = _published(ref["createdAt"]).isoformat()
        line = f"{published} 发布《{ref['title']}》"
        if historical and ref["postId"] in service_days:
            line += f"（供餐日 {service_days[ref['postId']]}）"
        # 没有正文可引用时 _quote 会退回标题，这里避免标题重复出现两次。
        if ref["quote"] != ref["title"]:
            line += f"：{ref['quote']}"
        entries.append(line)
    # 历史出售记录只能证明曾经发布。当前是否还有要重新核实，部分结果也要在末尾提醒。
    note = "这是当时的出售记录，今天是否还有要看原帖的最新情况。" if historical and re.search(r"卖|售|供应", query) else ""
    if historical and not note:
        note = "这些帖子曾经发布过，当前情况请以原帖更新为准。"
    if not complete:
        note += "这次只查到了部分帖子。"
    # 返回二元组。第一项给人读，第二项给页面做链接。上层可用 text, references = answer_posts(...) 分开接收。
    return lead + "\n" + "\n".join(entries) + ("\n" + note if note else ""), refs
