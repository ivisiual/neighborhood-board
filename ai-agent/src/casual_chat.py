"""Local, opt-in small talk. Only a profile term can survive as a reference."""
import re
from dataclasses import dataclass


CRAVINGS = {
    "fast_food": "一想到{name}，仿佛就闻到了炸薯条的香味。你是想解解馋，还是真饿了？",
    "pizza": "想吃{name}啦？喜欢咔嚓一口的就选薄底，喜欢松软的就选厚底。口味拿不定主意，还可以试试双拼。",
    "coffee": "想喝{name}啦？喜欢咖啡香浓一点就选美式，想喝得柔和点就试试拿铁。",
    "tea": "今天想喝{name}呀。想要清爽一点可以选果茶，想喝得绵密些就来杯奶茶。你偏哪种？",
    "hot_food": "说到{name}，感觉筷子都准备好了。你想吃点香辣的，还是来点清淡的？",
    "dessert": "给{name}留好位置啦？想尝个味儿可以挑小份，想多试几种就找个搭子一起分。",
}
FOODS = frozenset("汉堡 薯条 炸鸡 披萨 比萨 pizza 咖啡 拿铁 美式 奶茶 果茶 火锅 麻辣烫 烧烤 冰淇淋 冰激凌 甜品 蛋糕 甜甜圈".split())
LIFE = (
    (r"(?:请问)?(?:今天|明天|今晚|周末)?(?:的?天气(?:如何|怎么样|好吗)|会(?:不会)?下雨吗?)",
     "我查不了实时天气。要是准备出门，先看看手机天气里的逐小时预报，尤其是回程那一段。"),
    (r"(?:我)?(?:今天|这几天|最近)?(?:工作|上班|加班|学习)?(?:好|太|有点|很|真|特别)?累(?:死我|坏|瘫)?了?",
     "辛苦了。累的时候，先把今天的待办缩成一件事吧，其他的等歇一会儿再说。"),
    (r"(?:我)?(?:今天|现在|周末)?(?:好|太|有点|很|真)?无聊了?|(?:我)?(?:周末|今天)干点?啥好?",
     "来个一首歌的挑战？随机放首歌，趁它还没唱完，拍一张家里最像笑脸的东西。"),
    (r"(?:请|能不能)?(?:给我|跟我)?(?:讲|来|说)(?:一?个|段)?冷?笑话(?:听听|逗我开心)?",
     "为什么冰箱从不参加辩论？因为它一开口，大家就冷静了。"),
    (r"(?:我)?(?:今天|现在|肚子)?(?:好|太|有点|很|真)?饿(?:死我|坏)?了?",
     "肚子开始催单啦。你是有点饿，想垫一口，还是想正经吃顿饭？"),
    (r"(?:我)?(?:今天|最近)?(?:心情不好|不开心|有点烦|好烦|好难过)",
     "听起来今天不太顺。想说说发生了什么，还是想听个冷笑话换换心情？"),
    (r"我?(?:今天|现在)?(?:好|太|特别|很)?开心了?",
     "隔着屏幕都能感觉到你的好心情！今天有什么好事？"),
    (r"我?(?:今天|现在|今晚)?(?:不想|懒得)(?:做饭|下厨|开火)",
     "今天就让锅铲也歇一天吧。家里有面包、酸奶和水果的话，几分钟就能凑个简餐。"),
)

# Full clauses only. Never classify a request just because it mentions a brand.
# The placeholder stands for a literal, validated profile entry, never free text.
CRAVE = re.compile(r"那?我?(?:还是|就)?(?:今天|今晚|现在|中午|晚上)?(?:突然|忽然)?(?:好|有点|特别|超|很)?"
                   r"(?:想|想要|要)?(?:去)?(?:吃|喝|来|馋)(?:点|一?杯|一?份|个)?@(?:了|的汉堡|的薯条)?")
NEARBY = re.compile(r"(?:那|请问|帮我看看|帮我查一下)?(?:离我|我家|这儿|这里)?(?:最近的?|附近|周边)?"
                    r"(?:哪有|哪里有|哪儿有|有没有|有|能找到)?@?的?(?:这家|那家)?(?:门店|分店|店)?"
                    r"(?:附近|周边)?(?:在哪[里儿]?|哪里有|哪儿有|哪有|有没有|有吗|怎么走|有多远|开门了吗|几点关门)?吗?")
PRICE = re.compile(r"(?:那|请问)?@?的?(?:汉堡|套餐|咖啡|薯条|奶茶)?(?:今天|现在)?(?:有|有没有)?(?:啥|什么)?"
                   r"(?:优惠券?|折扣|活动|多少钱|几块钱|什么价|价格|贵不贵|便宜吗)(?:吗|多少)?")
STORE_ORDER = re.compile(r"(?:帮我|给我|替我|我想|我要)(?:点|叫|订|买)(?:[一二两三四五\d]份)?@(?:外卖)?")
LOCAL_STOCK = re.compile(r"(?:请问|那)?(?:今天|今晚|明天)?(?:我们|咱们|本)?(?:小区里?|社区里?|小区菜单|社区菜单|菜单上?)"
                         r"(?:今天|今晚|明天)?(?:(?:有|有没有|还有|能订|能买到)@?|@)(?:在售|可订|卖|能订|还有|多少钱)?吗?")
GROUP = re.compile(r"(?:那|请问)?(?:小区里?|社区里?)?(?:邻居|有人|街坊)?(?:有|有没有|发过|组织过|在)?@?的?(?:拼单|团购|拼团)帖?吗?")


@dataclass(frozen=True)
class Chat:
    text: str
    brand: str = ""


@dataclass(frozen=True)
class Lookup:
    intent: str
    subject: str


# “今天好累呀，讲个笑话吧”可以本地处理。只有每个分句都能识别时才合并回复，避免吞掉其他请求。
def life_reply(question):
    # A composite is local only if every clause is. Never discard a second
    # request for an order, a publication, or a private record.
    parts = re.split(r"[，,。；;！!？?]+", question)
    if len(parts) > 2:
        return None
    replies = []
    for part in parts:
        part = part.removeprefix("顺便").rstrip("呀啊呢吧啦哦～~")
        answer = next((answer for pattern, answer in LIFE if re.fullmatch(pattern, part)), None)
        if not answer:
            return None
        replies.append(answer)
    if len(replies) == 2 and "笑话" in parts[-1]:
        return ("辛苦啦，先歇口气。" if "累" in parts[0] else "好呀，来一个。") + replies[-1]
    # 字典保留插入顺序，同一条回复重复出现时只输出第一次。
    return "\n".join(dict.fromkeys(replies))


# 三种可能的返回值。Chat 当场答复，Lookup 让路由去查实际数据，None 表示交给后续逻辑。
def match_topic(text, profile, previous, memory):
    """Return a local reply, a live menu lookup, or leave the existing route alone."""
    question = re.sub(r"\s+", "", text).casefold().rstrip("？?。！!呀啊呢吧啦哦～~")
    if not question or "@" in question:
        return None
    life = life_reply(question)
    if life:
        return Chat(life)
    # 助手配置决定能识别哪些词。若同时匹配长词和短词，取最长的一个，减少部分命中。
    terms = profile.chat_brands
    key = max((k for k in terms if k in question), key=len, default=None)
    if not key and previous not in terms:
        return None
    # “我想吃麦当劳”给出话题。下一句“那附近有吗”没再提品牌时，可用 previous 还原指代。
    topic = key or previous
    name, category = terms[topic]
    # 用 @ 代表品牌位置，后面的句型可以复用。入口已经排除了原话中带 @ 的输入。
    clause = question.replace(key, "@", 1) if key else question
    # Allow a single same-topic aside ("想吃…，附近哪有") but never strip an
    # arbitrary clause, which might contain a veto or a different business task.
    parts = re.split(r"[，,。；;！!？?]", clause, maxsplit=1)
    if len(parts) == 2 and CRAVE.fullmatch(parts[0]) and parts[1]:
        clause = parts[1]
    # 同样提到品牌，“邻居发过拼单吗”需要查帖，“小区在卖吗”需要查在售菜单，先看助手是否有相应技能。
    if "search_posts" in profile.skills and GROUP.fullmatch(clause):
        past = "发过" if "过" in clause else "有"
        return Lookup("posts", f"邻居{past}{name}拼单吗")
    if "search_offers" in profile.skills and LOCAL_STOCK.fullmatch(clause):
        return Lookup("offers", name)
    # 真正点名了上次菜单里的菜，留给业务流程处理，不要提前当作口味闲聊。
    if key and any(title.casefold() in question for title in memory.get("menuTitles", ()) if title):
        return None
    if key and (CRAVE.fullmatch(clause) or clause == "@"):
        if name in FOODS and previous in terms and terms[previous][1] == category:
            if name == "汉堡":
                return Chat("汉堡胜出！喜欢酥脆的可以选炸鸡堡，想吃肉香浓一点的可以选牛肉堡。这里只是聊口味，还没下单。", previous)
            return Chat(f"那就把{name}列入心愿单！我这边没下单，具体有哪些口味要看门店菜单。", previous)
        return Chat(CRAVINGS[category].format(name=name), key)
    # 附近门店和实时价格没有可用工具。这些分支只给查询方法，不声称已经定位或查到优惠。
    if NEARBY.fullmatch(clause) and re.search(r"附近|周边|哪|门店|分店|怎么走|多远|有吗|开门|关门", clause):
        return Chat(f"我看不到你的位置，也查不了实时门店。打开地图搜“{name}”，按距离排序，出发前再看看营业时间。", topic)
    if PRICE.fullmatch(clause):
        channel = "外卖平台" if name in FOODS else "品牌小程序"
        return Chat(f"我查不了{name}的实时价格和优惠。可以在{channel}里选好门店，再比较单点和套餐的实付价。", topic)
    if key and name not in FOODS and STORE_ORDER.fullmatch(clause):
        return Chat(f"我没法替你在{name}下单。可以去品牌小程序选门店，记得看清是自取还是外送。", key)
    if previous and not key and re.fullmatch(r"我?(?:只是|就)?想?(?:解解馋|嘴馋|真饿了|饿坏了)", clause):
        return Chat("那就挑一份喜欢的小食，留点期待给下一顿。" if "馋" in clause
                    else "那就选份主食吧，别让小零食一个人扛起整顿饭。", previous)
    return None
