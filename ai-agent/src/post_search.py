"""Resident-to-resident post retrieval on the authorized rows supplied for this turn."""

import math
import re
import unicodedata
from collections import Counter
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from post_loan_match import loan_evidence, loan_request


SHANGHAI = ZoneInfo("Asia/Shanghai")
POST_LEAD = "找到了，可以点开下面的原帖看详情。"
_NUM = r"[零〇一二两三四五六七八九十百\d]+"
SPAN = re.compile(rf"(?:最近|过去|近|这|前)\s*(?P<n>{_NUM})\s*个?(?P<unit>星期|礼拜|天|日|周|月|年)"
                  r"|最近|近期|这几天|这两天|这周|本周|上周|这个月|本月|上个月|上月|前天|昨天|今天")
TIME_REPLY = re.compile(
    r"(?:那|如果|要是|只|就|想|改成|改看|换成|换到|换|看|是|范围|内|刚|新|才|"
    r"发(?:布|帖)?|贴|出来|上来|过|的|呢|吧|吗|呀|啊|[，,。！？?!\s])*"
)
HISTORICAL = re.compile(r"卖过|出过|租过|发过|写过|转让过|转租过|供应过|出现过|找过|借过|开过团|分享过|"
                        r"以前|曾经|历史|往期|过去|之前|上个?月|上周|昨天|前天")
_DIGITS = {ch: i for i, ch in enumerate("零一二三四五六七八九")} | {"两": 2, "〇": 0}


def _count(text):
    if text.isascii() and text.isdecimal():
        return min(int(text[:5]), 3660)
    value = digit = 0
    for char in text:
        if char in ("十", "百"):
            value += (digit or 1) * (10 if char == "十" else 100)
            digit = 0
        else:
            digit = _DIGITS.get(char, 0)
    return value + digit


def post_window(question, today=None):
    """Inclusive publication dates in Shanghai. A goal for today is not a publication filter."""
    end = today or datetime.now(SHANGHAI).date()
    match = SPAN.search(question)
    if not match:
        return None, end
    word = match.group()
    if match["n"]:
        days = _count(match["n"]) * {"天": 1, "日": 1, "周": 7, "礼拜": 7, "星期": 7, "月": 30, "年": 365}[match["unit"]]
        return end - timedelta(days=max(0, min(days, 3660) - 1)), end
    if word == "今天":
        if not re.search(r"今天.{0,8}(?:发布|发帖|发的|发了)|今天的帖", question):
            return None, end
        return end, end
    if word in ("昨天", "前天"):
        day = end - timedelta(days=1 if word == "昨天" else 2)
        return day, day
    if word in ("本周", "这周", "上周"):
        first = end - timedelta(days=end.weekday())
        return (first - timedelta(days=7), first - timedelta(days=1)) if word == "上周" else (first, end)
    if word in ("上月", "上个月", "本月", "这个月"):
        first = end.replace(day=1)
        if word.startswith("上"):
            last = first - timedelta(days=1)
            return last.replace(day=1), last
        return first, end
    return end - timedelta(days=1 if word == "这两天" else 6), end


def is_post_time_followup(text):
    return len(SPAN.findall(text)) == 1 and TIME_REPLY.fullmatch(SPAN.sub("", text)) is not None


def refine_post_question(text, previous=None):
    if not previous:
        return None
    if GOAL.search(previous):
        cleaned = text.strip(" ，,。？！?!")
        choice = GOAL_CHOICE.fullmatch(cleaned)
        if choice:
            direction = "清淡餐食" if choice["food"] else "运动搭子"
            when = SPAN.search(previous)
            return (when.group() if when else "") + "减脂只找" + direction
    if not is_post_time_followup(text):
        return None
    subject = SPAN.sub("", previous).strip(" ，,。?!！？")
    if not subject:
        return None
    replacement = SPAN.search(text).group()
    if replacement == "今天" and not re.search(r"发布|发帖|发的", subject):
        replacement = "近一天"
    return replacement + subject


def is_historical_question(question):
    return HISTORICAL.search(question) is not None


# Equivalences for common neighborhood terms. Object forms remain specific: a paper cup
# is not a plastic cup, a parking space is not a flat, and pork soup is not a rice meal.
_ALIASES = {
    "早餐": ("早餐", "早饭"),
    "夜宵": ("夜宵", "宵夜"),
    "猪脚饭": ("猪脚盖浇饭", "猪脚盖饭", "猪蹄盖饭", "猪手盖饭", "猪蹄饭", "猪手饭", "猪脚饭"),
    "塑料杯": ("塑胶杯子", "塑料杯子", "塑胶杯", "塑料杯"),
    "门禁卡": ("门禁卡", "门卡", "小区出入卡"),
    "自行车": ("自行车", "单车", "脚踏车"),
    # Match the complete action before a following tool alias can consume its last
    # character (二手电钻, 转手电钻 versus 手电钻).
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
_REPLACE = {word: key for key, words in _ALIASES.items() for word in words}
_ALIAS = re.compile("|".join(map(re.escape, sorted(_REPLACE, key=len, reverse=True))))
GOAL = re.compile(r"减肥|减脂|控制体重|瘦身|减重")
GOAL_CHOICE = re.compile(
    r"(?:那|我|还是|先|只|换成|换|更想|想|看看|找找|了解|找|看|选|个|点)*"
    r"(?:(?P<food>吃的|饮食|轻食|清淡餐食|清淡的|低脂餐|餐食)|"
    r"运动搭子|一起运动|散步搭子|运动的|运动|锻炼|健身)"
    r"(?:这个方向|方面|方向|吧|呢|呀|的)?"
)
LIGHT = re.compile(r"轻食|少油|清淡|低脂|低卡|减脂餐|蔬菜沙拉")
SPORT = re.compile(r"健走|跑步|夜跑|晨跑|慢跑|运动|散步|羽毛球|乒乓球|瑜伽|骑行")
INVITE = re.compile(r"组队|组局|开局|约局|凑一桌|结伴|搭子|约着|约[人伴]|找伴|邀约|招募|参加|招人|一起|约球|约跑|同行|"
                    rf"约(?=(?:周末|今天|明天)?(?:{SPORT.pattern}))")
ROOM = re.compile(r"转租|出租|招租|找租客|寻租客|找房|租房|求租|租屋|承租|整租|合租")
WANT_HOUSING = re.compile(r"(?:想|需要|求|打算)(?:在.{1,6})?(?:整租|合租|租房)")
HOUSING_GUIDE = re.compile(r"指南|攻略|避坑|防骗|经验分享|小贴士")
RECIPE = re.compile(r"菜谱|食谱|做法|怎么做|制作步骤")
EXPERIENCE = re.compile(r"经验|心得|教程|攻略|照着做|(?:写过|分享过?).{0,12}(?:怎么|怎样|如何|步骤|方法)")
EXPERIENCE_OFFER = re.compile(r"经验|心得|教程|攻略|步骤|第一步|亲测|实测|分享.{0,10}方法|先.{1,30}再")
EXPERIENCE_DENIED = re.compile(r"(?:求|求教|请教|不提供|不分享|没有).{0,8}(?:经验|心得|教程|攻略|方法)")
BEGINNER = re.compile(r"刚学|刚开始学|零基础|新手|初学")
EXPERT_ONLY = re.compile(r"仅限熟手|只收熟手|不带新手|谢绝新手|不收新手|(?<!不)需要基础")
BORROW_DURATION = re.compile(r"(?:用|借)(?:上|个)?(?:半|一|两|三|几|[0-9]+)(?:个?小时|天|晚上?|周|分钟)")
MAINTENANCE = re.compile(r"清洁|清理|清洗(?!衣机)|清|更换|换|拆装|拆卸|安装")
RECIPE_REQUEST = re.compile(r"求教|请教|请问|求助|怎么做[?？]?$|求.{0,10}(?:做法|食谱|菜谱)")
RECIPE_DENIAL = re.compile(r"(?:不|没有|没)(?:会|想|能|方便)?(?:分享|提供|公开|教)|保密")
RECIPE_POST = re.compile(r"分享|教程|步骤|自制|家常做法|做法(?:如下|是)|(?:菜谱|食谱)\s*[:：]")
RECIPE_STEPS = re.compile(r"(?:先|再|然后|最后|第一步).{0,10}(?:拌|炒|蒸|煮|炖|焖|切|洗|烤|揉|腌|炸|焯|沥)")
SPACE = re.compile(r"车位|停车|商铺|铺面|办公位|摊位|仓库|店面")
WANT = re.compile(r"求捐赠|求[购租借赠收]|求一|求个|求助|想收(?:个|一)?|想买|想借|上门收|有没有人(?:出|有)|"
                  r"谁有|收一(?:个|把|台|套|张|份)|寻找房源|想找房|有人(?:出|卖|转)吗")
GIVE = re.compile(r"转卖|转让|出让|出售|出租|转租|出手|闲置|赠送|出一|售|供应|招租|有需要|可自取|可借|可以借|可出借|可外借|送一|出借|短借|免费送|预订")
FOUND = re.compile(r"捡到|拾到|拾得|寻失主|招领|找到失主")
LOST = re.compile(r"丢了|弄丢|遗失|丢失|不见了|寻物|丢的|丢过|找失物")
LOAN = re.compile(r"借用|借到|借一|借个|借把|借台|借出|短借|出借|借给|可以借|可借|愿意借|外借|只借|仅借")
ITEM_TRADE = re.compile(r"二手|转让|转手|转卖|出让|想买|求购|求收|想收|(?:愿意|在|有人|邻居)出(?!借|租|售|过)")
ITEM_SALE = re.compile(r"转让|转手|转卖|出让|出手|低价出|便宜出|只出|出一|卖|售(?!后)")
SECONDHAND = re.compile(r"二手|闲置|成新|[0-9]+\s*(?:块|元)|自取|赠送|免费送")
NOT_FOR_SALE = re.compile(r"只借|仅借|不(?:再|想|会|可|能)?(?:转让|转手|转卖|出让)|只(?:供|能)?外借")
POOL = re.compile(r"拼单|团购|拼团|组团|凑单|拼一[份单]|一起买|开团")
REPAIR = re.compile(r"维修|修理|修好|修车|修(?=自行车|电器|水管|空调|电脑|水龙头)")
RETIRED = re.compile(r"已(?:经)?(?:租出|转租出|转让|结束|送出|售罄|卖出|出完|借出)|不再(?:卖|出租|转租)|停止招募")
NEGATIVE_SALE = re.compile(r"不(?:出(?!借)|卖|售|转租)|没有.{0,4}卖|只分享|求做法|菜谱|做法分享")
NEGATIVE_LOAN = re.compile(r"(?:不|谢绝)(?:外借|出借|借)|只售|只卖")
META = re.compile(r"(?:谁|哪位|有人|有(?:没有)?(?:邻居|住户))(?:在|会|想要)?(?:想(?:买|租|借(?!给))|"
                  r"求(?:购|借|租|收)|想收|想?找房|需要|缺)|求购帖|求借帖|求租帖")
GIFT_SEEKER = re.compile(r"求赠|求捐赠|求免费(?:送|领)|(?:希望|想要|想)(?:获赠|受赠|免费领)|有谁(?:愿意|能)送")
GIFT = re.compile(r"求赠|求捐赠|可(?:以)?送(?!货|餐|达|修)|愿意送|赠送|免费(?:送|领|赠)|白送|无偿(?:送|给|赠)|捐赠|送给|有(?:没有)?(?:人|邻居)送")
OFFERED_GIFT = re.compile(r"赠送|^(?:搬家|闲置)?送(?!货|餐|达|修|检)|送(?:给|人|出|一)|"
                          r"免费(?:送(?!货|餐|达|修)|赠|自取|领取|来拿)|白送|无偿(?:给|赠|送)|捐赠|自取送|可以送(?!货|餐|达|修)")
GIFT_WITHHELD = re.compile(r"不(?:再|打算|能|可)?(?:免费送|赠送|送人|送给)|只卖不送|"
                           r"买.{1,12}(?:附赠|赠送|才送)|满.{1,5}(?:元|件)(?:才)?(?:送|赠)")
EVENT_INQUIRY = re.compile(r"求教|求助|请教|打听|请问|哪里有|哪儿有|有没有.{0,8}(?:活动|组局|组队)|"
                           r"(?:谁|有人).{0,3}(?:组局|组队|约局|在玩).{0,3}[？?吗]|想(?:报名|参加|加入)|不会玩")
EVENT_DENIAL = re.compile(r"(?:不再|没有|不|未)(?:组织|组队|组局|约人|招人|招募|开局)|已(?:经)?(?:满员|散场|取消)")
EVENT_OFFER = re.compile(r"邀(?:请|约)|欢迎(?:报名|加入|参加|新手)|招募|还差.{0,3}[位人个]|(?:我|我们)来组局|一起凑一桌")
ASK_LOSER = re.compile(r"谁.{0,3}丢|找失主|寻失主|有人丢|哪位.{0,3}丢")
HOUSE_FEATURE = re.compile(r"车位|阳台|养宠物|养猫|养狗|电梯|独卫|独立卫浴|采光|朝南|朝北|朝东|"
                           r"朝西|整租|合租|主卧|次卧|地铁|短租|长租|[一二两三四五1-5](?:居室|室(?:[一二两三1-3]厅)?|房)")
NEGATED_FEATURE = re.compile(r"(?:没有|没带|不带|不含|无|不允许|不接受|不能|不可|禁止|不支持)$")
SELL = re.compile(r"谁有|谁手里有|有闲置|有没有.{0,12}(?:闲置|转让|多余)|卖过|卖|售|转让|供应|闲置|转租|借")
PRIVATE = re.compile(r"\d{7,}|(?:\d[ -]?){7,}|[\w.+-]+@[\w.-]+\.[a-z]{2,}|https?://|www\.|"
                     r"微信|手机号|电话号码|门牌|住址|家住|住在|房号|详细地址|联系电话|二维码|"
                     r"加(?:我)?[v微]|(?:vx|wx|QQ|电话|地址)\s*[:：]|"
                     r"[\w一二三四五六七八九十]+(?:号楼|栋|幢|单元)|\d{2,}[号室]|(?:路|街|巷|弄)\s*\d+",
                     re.I)
WORDS = re.compile(r"[\u3400-\u9fff]+|[a-z0-9]+")
# Remove speech acts, time spans and category words to score the requested object.
FILLER = re.compile(r"能不能|有没有人|有没有|有没|有没有在|过去|这几天|有邻居|邻居们?|社区里|小区里?|"
                    r"朋友|想知道|请问|请帮我|问一下|还有|有谁|谁手里有|手里|有人|人有|哪位|求问|最近|"
                    r"在找房|房源|找房|出租|转租|求租|租房|有没有|闲置|二手|转让|转卖|出售|卖过|供应过|"
                    r"自提|自取|卖|店家|摊主|帮忙|附近|打孔用|方便|弄丢|我的|想借|能借到|借到|借用|借个|"
                    r"丢了|掉了|捡到|拾到|拾得|招领|活动|门口|组织|找人|组团买|团购|拼单|开团|参加|"
                    r"可不可以|谁有|分享|发过|发帖|发布|帖子|想买|求购|求借|借|帮|麻烦|可以|"
                    r"想|我|一[个把台张]|有|在|要|的|过|谁|找|人|了|没|能|和|吗|呢|啊|吧|么|个|点")


def _norm(text):
    return _ALIAS.sub(lambda match: _REPLACE[match.group()], unicodedata.normalize("NFKC", text).lower())


# Only public categories and catalog nouns may survive as a follow-up subject.
# Retrieval itself also supports unseen objects; an unknown noun is never saved verbatim.
_MEMORY_OBJECT = re.compile(
    r"(?:(?:番茄|西红柿|土豆|青椒|咖喱|清炖|红烧|清炒|香菇|葱香|双菇|广式|隆江|焖|葱爆|蒜香|香煎|清蒸|"
    r"折叠|便携|迷你|实木|一次性|透明|带盖|小|大|儿童|厨房))*"
    r"(?:"
    r"早午餐|早餐|夜宵|下午茶|猪脚饭|盖浇饭|牛腩饭|牛柳|鸡柳|鱼片|鸡翅|豆腐|排骨|小笼包|塑料杯|玻璃杯|纸杯|钥匙|门禁卡|公交卡|耳机|雨伞|行李箱|"
    r"(?:扭力|扭矩|力矩|活动|梅花|套筒|内六角)?扳手|(?:萝卜丝|南瓜|葱油|土豆|鸡蛋|韭菜|红豆|玉米)饼|"
    r"编织|钩针|书法|观鸟|骑行|口琴|瑜伽|乒乓球|"
    r"(?:洗衣机|净水器|空气净化器|空调|冰箱|油烟机)(?:滤网|滤芯|排水管|密封圈|过滤器)?|"
    r"自行车|电钻|梯子|婴儿车|书桌|露营椅|折叠椅|空气炸锅|羽毛球|跑步|散步|运动|"
    r"车位|蓝莓|香蕉|纸巾|鸡蛋|牛奶|绘本|玩具|图书|猫粮|蔬菜沙拉|沙拉|红糖馒头|馒头|蒸鱼)"
)


def post_subject(question):
    """Return a bounded, nonidentifying search topic for a date-only follow-up."""
    if not isinstance(question, str) or PRIVATE.search(question):
        return None
    query = _norm(question)
    if GOAL.search(query):
        when = SPAN.search(query)
        time_prefix = when.group() if when else ""
        choice = re.search(r"只找(?:清淡餐食|运动搭子)", query)
        return time_prefix + ("减脂" + choice.group() if choice else "找轻食或运动搭子减脂")
    if ROOM.search(query):
        action = "有人在找房" if META.search(query) else "有人转租"
        features = [("" if positive else "不能") + name for name, positive in _house_features(query).items()]
        subject = "，".join([action, *features])
        if not _object_terms(query).issubset(_object_terms(subject)):
            return None
        return ("历史" if is_historical_question(query) else "") + subject
    hit = _MEMORY_OBJECT.search(query)
    if not hit or not _object_terms(query).issubset(_grams(hit.group())):
        return None
    noun = hit.group()
    prefix = "历史" if is_historical_question(query) else ""
    if RECIPE.search(query):
        return prefix + noun + "做法"
    if LOST.search(query) or FOUND.search(query):
        return prefix + ("有人丢了" if ASK_LOSER.search(query) else "捡到") + noun
    if META.search(query):
        return prefix + ("有人求借" if "借" in query else "有人求购") + noun
    if GIFT.search(query):
        return prefix + "赠送" + noun
    if POOL.search(query):
        return noun + "拼单"
    if EXPERIENCE.search(query):
        action = MAINTENANCE.search(query)
        return prefix + (action.group() if action else "") + noun + "经验"
    if INVITE.search(query):
        return prefix + ("新手" if BEGINNER.search(query) else "") + "一起" + noun
    if REPAIR.search(query):
        return "维修" + noun
    if "借" in query:
        duration = BORROW_DURATION.search(query)
        return prefix + "借用" + noun + (duration.group() if duration else "")
    if ITEM_TRADE.search(query):
        return prefix + "转让" + noun
    if re.search(r"卖|售|供应|出过", query):
        return ("卖过" if is_historical_question(question) else "出售") + noun
    return "闲置" + noun if "闲置" in query else noun


def _grams(text):
    terms = set()
    for word in WORDS.findall(text):
        if word.isascii() or len(word) < 2:
            terms.add(word)
        else:
            terms.update(word[i:i+2] for i in range(len(word)-1))
    return terms


def _object_terms(query):
    # Remove the requested action separately from the object; otherwise cross-word
    # bigrams like “买燕” work accidentally only when a listing repeats the question.
    core = SPAN.sub(" ", query).replace("历史", " ")
    core = re.sub(r"(早餐|下午茶|夜宵)帖(?!子)", r"\1 ", core)
    core = ASK_LOSER.sub(" ", GIFT.sub(" ", META.sub(" ", core)))
    if ITEM_TRADE.search(query):
        core = ITEM_TRADE.sub(" ", core)
    if GIFT.search(query):
        core = re.sub(r"住户|多出来|多余|空余|看看|(?:搬家|打包)用[，,]|免费", " ", core)
    if ROOM.search(query):
        core = re.sub(r"房源|房屋|房东|房子|房间|租户|租客|哪家|看看|现在|可以|带", " ", ROOM.sub(" ", core))
    if LOAN.search(query) or "借" in query:
        core = BORROW_DURATION.sub(" ", core).replace("院里", " ")
        core = LOAN.sub(" ", core).replace("愿意", " ")
    if RECIPE.search(query):
        core = re.sub(r"大家|搜搜|看看|想搜|搜|分享|介绍", " ", RECIPE.sub(" ", core))
    if INVITE.search(query):
        core = BEGINNER.sub(" ", INVITE.sub(" ", core)).replace("打", " ")
    if EXPERIENCE.search(query):
        core = re.sub(r"照着做|经验|心得|教程|攻略|自己|怎么|怎样|如何|步骤|方法|记得|写过|找给我看|想看|翻出来|找找|原文|原帖", " ", core)
        # Separate the operation and the part from the appliance. Word order
        # varies between requests (“清洗衣机滤网”) and posts (“洗衣机清滤网”).
        core = MAINTENANCE.sub(" ", core)
        core = re.sub(r"(?=滤网|滤芯|排水管|密封圈|过滤器)", " ", core)
    if POOL.search(query):
        core = POOL.sub(" ", core).replace("买", " ")
    core = REPAIR.sub(" ", FILLER.sub(" ", core))
    return {t for t in _grams(core) if len(t) >= 2}


def _published(instant):
    if not isinstance(instant, str):
        return None
    try:
        stamp = datetime.fromisoformat(instant.replace("Z", "+00:00"))
        return stamp.astimezone(SHANGHAI).date() if stamp.tzinfo else None
    except (TypeError, ValueError, OverflowError):
        return None


def _active_invitation(title, body):
    full = title + " " + body
    if EVENT_DENIAL.search(full):
        return False
    if EVENT_INQUIRY.search(full) and not EVENT_OFFER.search(full):
        return False
    return INVITE.search(full) is not None


def _role_supported(query, title, body, category, historical):
    full = title + " " + body
    wanted = bool(WANT.search(title) or (WANT.search(body) and not GIVE.search(title)))
    if not historical and RETIRED.search(full):
        return False
    if ROOM.search(query):
        seeking_tenant_post = bool(META.search(query))
        primary_subject = re.split(r"(?:附带|含有|自带|配有|附赠|带有|赠送|带|含)", title, maxsplit=1)[0]
        if SPACE.search(query) is None and SPACE.search(primary_subject):
            return False
        wanted = wanted or bool(WANT_HOUSING.search(title))
        if HOUSING_GUIDE.search(title):
            return False
        if seeking_tenant_post:
            return wanted and bool(ROOM.search(full))
        return not wanted and re.search(r"转租|出租|招租|合租|整租", full) is not None and not NEGATIVE_SALE.search(full)
    if RECIPE.search(query):
        if RECIPE_REQUEST.search(title) or RECIPE_DENIAL.search(full):
            return False
        return bool(RECIPE_STEPS.search(body) or (RECIPE.search(full) and RECIPE_POST.search(full)))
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
    if LOST.search(query) or FOUND.search(query):
        asks_for_finder = not ASK_LOSER.search(query)
        if asks_for_finder:
            return bool(FOUND.search(title) or (FOUND.search(body) and not LOST.search(title)))
        return bool(LOST.search(title))
    if GIFT.search(query):
        recipient = bool(GIFT_SEEKER.search(title) or (GIFT_SEEKER.search(body) and not OFFERED_GIFT.search(title)))
        if META.search(query) or re.search(r"(?:谁|有人|邻居|住户).{0,4}求(?:赠|捐赠)", query):
            return recipient
        return not (wanted or recipient or GIFT_WITHHELD.search(full)) and bool(OFFERED_GIFT.search(full))
    if META.search(query):
        return wanted
    if wanted and (SELL.search(query) or LOAN.search(query) or REPAIR.search(query)):
        return False
    if LOAN.search(query) or "借" in query:
        if re.search(r"(?:用|借).{0,3}晚", query) and re.search(r"仅限白天|只借白天|不能过夜|不借过夜", full):
            return False
        return bool(LOAN.search(full) and not NEGATIVE_LOAN.search(full))
    if REPAIR.search(query):
        return bool(REPAIR.search(full) and not wanted)
    if POOL.search(query):
        return category == "sams" or bool(POOL.search(full))
    if INVITE.search(query):
        return _active_invitation(title, body) and not (BEGINNER.search(query) and EXPERT_ONLY.search(full))
    # A post that only lends an item does not establish that it can be bought.
    # Explicit both-for-sale-and-loan offers can answer either direction.
    if category == "idle" and (ITEM_TRADE.search(query) or re.search(r"卖|售|出过|闲置", query)):
        if wanted or NOT_FOR_SALE.search(full) or NEGATIVE_SALE.search(full):
            return False
        if ITEM_SALE.search(full):
            return True
        if LOAN.search(full) or RECIPE.search(title) or EXPERIENCE.search(full) or REPAIR.search(title):
            return False
        return bool("闲置" in query or ITEM_TRADE.search(query) or SECONDHAND.search(full))
    if re.search(r"卖|售|供应|出过", query):
        return (category == "meal" or bool(GIVE.search(full))) and not NEGATIVE_SALE.search(full)
    if ITEM_TRADE.search(query) or re.search(r"闲置|谁手里有", query):
        return category == "idle" and not wanted
    return True


def _public_clauses(body):
    # Keep a contiguous public excerpt. Omit complete clauses containing personal contacts
    # or private addresses instead of exposing these fields in an automatically quoted reply.
    return [c.strip() for c in re.split(r"[。！？!?；;\n]+", body) if c.strip() and not PRIVATE.search(c)]

DENIAL = re.compile(r"没有(?:在卖|出售|供应|提供|做)?|不再(?:供应|出售|转租|出借)|"
                    r"(?:暂时不|暂不|不)(?:供应|出售|转租|出借|提供|卖|做)")
COLOUR = re.compile(r"(?:酒红|玫红|橙|红|黄|绿|青|蓝|紫|粉|黑|白|灰|棕|褐|米白|咖啡)色")
ACCESSORY = re.compile(r"收纳袋|包装袋|保护套|保护壳|配件|替换芯|替换头|备用罩|"
                       r"(?:杯|锅|壶|瓶|镜头|电池)盖|内胆|底座|刀片|过滤芯|滤芯|电源线|充电线|遥控器|密封圈")
BUNDLED = re.compile(r"附送|附赠|另送|加赠|随附|附带|自带|配有|(?:含|带)(?:一个|原装)?$")
SPLIT_SALE = re.compile(r"(?:可|能|愿意)(?:以)?(?:单[卖出购]|分开(?:卖|出)|拆卖)")
AMENITY_DENIAL = re.compile(r"(?:不接受|不允许|禁止|不支持|不能|没有|不带|不含)([\u3400-\u9fff]{2,8})")


def _accessory_listing(query, title, body):
    """Distinguish a listed component from a complete item sold with an extra."""
    if not (SELL.search(query) or WANT.search(query) or GIFT.search(query)
            or re.search(r"想买|有(?:没有)?闲置|谁出", query)):
        return False
    requested = {m.group() for m in ACCESSORY.finditer(query)
                 if not BUNDLED.search(query[:m.start()])}
    listed = list(ACCESSORY.finditer(title))
    bundled = {m.group() for m in listed if BUNDLED.search(title[:m.start()])}
    parts = {m.group() for m in listed} - bundled
    separate = bool(SPLIT_SALE.search(title + "。" + body))
    if requested:
        # A whole-item offer that mentions its component is not an offer for
        # the component alone unless the owner explicitly permits splitting.
        if listed:
            return not (requested & parts or (separate and requested & bundled))
        return not (separate and requested <= set(ACCESSORY.findall(body)))
    return bool(parts)


def _opposite_amenity(query, evidence, terms):
    asserted = _house_features(evidence)
    if any(asserted.get(name) != positive for name, positive in _house_features(query).items()):
        return True
    for match in AMENITY_DENIAL.finditer(evidence):
        denied = match[1]
        if denied in query and match[0] not in query and _grams(denied) & terms:
            return True
    return False


def _house_features(text):
    return {match[0]: not NEGATED_FEATURE.search(text[:match.start()])
            for match in HOUSE_FEATURE.finditer(text)}


def _denies_requested_object(text, terms):
    for clause in re.split(r"[,，。；;！？!?\n]", text):
        denial = DENIAL.search(clause)
        if denial and terms and terms <= _grams(clause[denial.end():]):
            return True
    return False


def _quote(body, title, terms):
    return max(_public_clauses(body), key=lambda c: len(terms & _grams(_norm(c))), default=title)[:100]


def answer_posts(question, rows, *, today=None, complete=True):
    today = today or datetime.now(SHANGHAI).date()
    start, end = post_window(question, today)
    historical = is_historical_question(question)
    query = _norm(question)
    goal = bool(GOAL.search(query))
    food_only = goal and "只找清淡餐食" in query
    sport_only = goal and "只找运动搭子" in query
    category_only = bool(ROOM.search(query) or POOL.search(query) or RECIPE.search(query))
    sports_partner = not goal and bool(SPORT.search(query) and INVITE.search(query))
    terms = _object_terms(query)
    loan = None if META.search(query) or ROOM.search(query) or FOUND.search(query) or LOST.search(query) else loan_request(query)
    candidates = []
    for row in rows:
        title, body = row.get("title"), row.get("body") or ""
        if not row.get("postId") or not isinstance(title, str) or not title.strip() or PRIVATE.search(title):
            continue
        if not isinstance(body, str) or row.get("state") not in ({"open", "closed"} if historical else {"open"}):
            continue
        day = _published(row.get("createdAt"))
        if day is None or day > end or (start and day < start):
            continue
        category = row.get("category")
        t, b = _norm(title[:160]), _norm(" ".join(_public_clauses(body)))
        if any(colour not in t + b for colour in COLOUR.findall(query)):
            continue
        if _accessory_listing(query, t, b):
            continue
        if ROOM.search(query) and _opposite_amenity(query, t + "。" + b, terms):
            continue
        if _denies_requested_object(_norm(title + "。" + body), terms):
            continue
        if not _role_supported(query, t, b, category, historical):
            continue
        matched_loan = False
        if loan and category == "idle":
            eligible, matched_loan = loan_evidence(loan, t, b)
            if not eligible:
                continue
        meal_clue = not sport_only and category == "meal" and LIGHT.search(t + b)
        if "今天" in query and row.get("serviceDate") != today.isoformat():
            meal_clue = False
        activity_clue = not food_only and SPORT.search(t + b) and _active_invitation(t, b)
        if sports_partner:
            specific = [s for s in SPORT.findall(query) if s != "运动"]
            if not (_active_invitation(t, b) and SPORT.search(t + b) and
                    (not specific or any(s in t + b for s in specific))):
                continue
        if goal and not (meal_clue or activity_clue):
            continue
        candidates.append((row, day, _grams(t), _grams(b), matched_loan))
    doc_freq = Counter(term for _, _, t, b, _ in candidates for term in (t | b) & terms)
    weights = {term: 1 + math.log((1 + len(candidates)) / (1 + doc_freq[term])) for term in terms}
    ranked = []
    for row, day, title_terms, body_terms, matched_loan in candidates:
        overlap = terms & (title_terms | body_terms)
        coverage = len(overlap) / len(terms) if terms else 0.0
        # A category match alone cannot make a paper cup answer a plastic-cup request.
        if goal or sports_partner or (category_only and not terms):
            score = 1.0
        elif not overlap or (coverage < .75 and not (
                coverage >= .5 and set("".join(overlap)) == set("".join(terms)))):
            if not matched_loan:
                continue
            # A title-grounded equivalent is a secondary route after exact lexical matching.
            score = .8
        else:
            score = sum(weights[t] * (1.5 if t in title_terms else 1) for t in overlap) / sum(weights.values())
        ranked.append((score, day, str(row["postId"]), row))
    ranked.sort(key=lambda item: (-item[0], -item[1].toordinal(), item[2]))
    refs = []
    service_days = {}
    seen = set()
    for _, day, post_id, row in ranked:
        if post_id in seen:
            continue
        title = row["title"].strip()[:160]
        refs.append({"postId": post_id, "title": title, "createdAt": row["createdAt"],
                     "quote": _quote(row.get("body") or "", title, terms)})
        if row.get("category") == "meal" and row.get("serviceDate"):
            service_days[post_id] = row["serviceDate"]
        seen.add(post_id)
        if len(refs) == 3:
            break
    period = ""
    if start:
        if start == end:
            period = "今天发布的" if start == today else f"{start.isoformat()} 发布的"
        else:
            period = f"{start.isoformat()} 至 {end.isoformat()} 发布的"
    if not refs:
        where = f"我查了本小区{period}帖子" if period else "我查了本小区目前可见的帖子"
        subject = post_subject(question)
        obj = _MEMORY_OBJECT.search(subject or "")
        if food_only:
            msg = f"{where}，没找到明确写着轻食、少油或清淡的供餐帖。要看看运动搭子吗？"
        elif sport_only:
            msg = f"{where}，没找到邻居发的运动邀约。也可以换个方向，看看清淡餐食。"
        elif goal:
            msg = f"{where}，还没找到明确提到清淡餐食或相约运动的线索。你今天更想看看吃的，还是找个运动搭子？"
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
        elif obj and historical and re.search(r"卖|供应|售", query):
            msg = f"{where}，没找到有人发布出售「{obj.group()}」的记录。要不要把时间再往前看？"
        elif obj:
            msg = f"{where}，还没找到符合你条件的「{obj.group()}」帖子。"
        else:
            msg = f"{where}，还没找到能回答这件事的原帖。"
        if not complete:
            msg += "这次只查到了部分帖子。"
        return msg, []
    lead = POST_LEAD
    if goal:
        direction = "清淡餐食" if food_only else ("运动搭子" if sport_only else "清淡餐食或运动搭子")
        lead = f"想找{direction}的话，可以先看看这些帖子。"
    if historical and re.search(r"卖|售|供应", query):
        lead = "有邻居发过相关的出售帖。"
    entries = []
    for ref in refs:
        published = _published(ref["createdAt"]).isoformat()
        line = f"{published} 发布《{ref['title']}》"
        if historical and ref["postId"] in service_days:
            line += f"（供餐日 {service_days[ref['postId']]}）"
        if ref["quote"] != ref["title"]:
            line += f"：{ref['quote']}"
        entries.append(line)
    note = "这是当时的出售记录，今天是否还有要看原帖的最新情况。" if historical and re.search(r"卖|售|供应", query) else ""
    if historical and not note:
        note = "这些帖子曾经发布过，当前情况请以原帖更新为准。"
    if not complete:
        note += "这次只查到了部分帖子。"
    return lead + "\n" + "\n".join(entries) + ("\n" + note if note else ""), refs
