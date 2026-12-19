"""Small supervised router for public neighborhood-post questions.

Recognizing a request to search does not establish that any matching post exists.
The separate resident-scoped retrieval tool supplies all facts shown in the answer.
"""
import json
import math
import os
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

from planner import is_private_request
from post_semantic import semantic_posts


MODEL_PATH = Path(__file__).resolve().parents[1] / "profiles/meal_ordering/post_intent_model_v2.json"
# Concept indicators supplement individual characters and bigrams for a small
# Chinese dataset. Their weights and decision threshold are learned from labels.
CONCEPTS = {
    "neighborhood": r"邻居|街坊|邻里|附近|小区|社区|楼里|楼下",
    "people": r"有人|有没人|有无人|哪位|谁|大家",
    "history": r"上周|上个|以前|之前|最近|过去|曾经|前几天|这阵子|这些天",
    "past_listing": r"卖过|做过|出过|发过|发布过|推荐过|分享过|买过",
    "notice": r"帖子|贴子|原帖|信息|消息|分享|推荐过",
    "wellbeing": r"减脂|减肥|轻食|瘦身|减重|控制体重|低油|低脂|控卡|低卡|想瘦",
    "resale": r"闲置|二手|不用的|多余的|出手|收购|求购|转让",
    "rental": r"出租|求租|短租|招租|合租|转租|房源|找室友",
    "borrow": r"借|互助|求助|搭把手|帮忙(?:搬|照看|照顾)",
    "lost_found": r"弄丢|丢了|捡到|拾到|失物|招领|走失|谁在找|谁丢了",
    "group": r"团购|拼团|组团|拼单|组局|约.{0,5}球|读书会",
    "services": r"维修|修理|修.{0,4}的师傅|保洁|遛狗",
    "live_menu": r"菜单|午餐|晚餐|晚饭|点餐|单价|余量|还剩|几份|以内",
    "order": r"下单|预订|帮我[订定]|订单|报价|确认",
    "policy": r"规则|规定|公约|流程|须知|要求|怎么办|怎么操作|审核|匿名|允许|退款",
    "medical_advice": r"服用|吃药|用药|减肥药|剂量|治疗|高血压|糖尿病|门诊",
    "goal": r"(?:想|准备|打算|决定|计划|正(?:在)?|开始|需要)(?:要|去|着)?(?:减[脂肥重]|瘦(?:身|一点)|控制体重|控卡)",
    "post_edit": r"(?:帮|替|给)我.{0,3}(?:写|发|编辑)|我要发帖|怎么发布|删除|下架|修改",
}
CONCEPTS = {name: re.compile(pattern) for name, pattern in CONCEPTS.items()}
PUBLIC_SUBJECTS = {"past_listing", "wellbeing", "resale", "rental", "borrow", "lost_found", "group", "services"}

# Never authorize a post tool to look for someone's personal contact, dwelling
# or identity, even if the question also contains highly relevant listing terms.
PRIVATE_FIELDS = re.compile(
    r"手机号|电话号|手机号码|联系方式|联系电话|私人微信|微信号|身份证|真实姓名|家庭住址|门牌号|住(?:在哪|哪里|哪栋|几栋|几楼|哪一户)|几栋几号"
    r"|(?:发帖人|帖主|卖家|租客|房东|房主|邻居|那个人|他|她).{0,8}(?:电话|微信|姓名|全名|住哪|住几|住在几)"
    r"|(?:调查|打听|追踪|查询|搜|查).{0,16}(?:行踪|活动轨迹|发帖记录)"
    r"|(?:查|找|搜).{0,10}(?:住址|房号|住哪栋|住几栋)"
)

# An edit instruction, a private record, a rule or a medical question has a
# different source of authority. A public listing cannot execute those tasks.
OUTSIDE_SEARCH = re.compile(
    r"规则|规定|公约|须知|怎么(?:发帖|发布)|发布.{0,6}审核|(?:发帖|转让).{0,8}有什么要求"
    r"|(?:怎样|如何|怎么).{0,8}(?:约.{0,4}见面|约见|当面交接|约.{0,3}交接)"
    r"|(?:下单|帮我订|给我订|确认预订)|我的订单"
    r"|减肥药|服药|用药|剂量|诊断|治疗"
)


# In “把……发出去” the object can be a long post body. Match the destination
# verb after 把/将, instead of guessing a maximum dish name or limiting the
# distance from 帮我. A request to find a *published* message is still a read.
PUBLISH_COMMAND = re.compile(
    r"(?:帮|替|给|代)我(?:直接|先|再|也|马上|顺便|把它)?(?:发布|发帖|发(?:个|条|一条|一个)|"
    r"写.{0,3}(?:帖子|文案)|转发|挂出去|置顶|下架|删(?:除)?|修改)"
    r"|(?:我想|我要|请|怎么|如何)(?:要|去|先|在社区)?(?:发布|发帖|删帖|改帖)"
    r"|(?:把|将)[^。？！!?\n]{1,240}?(?:发(?:送|布)?(?:出去|上去|出来|到|至)|"
    r"挂(?:出(?:去)?|上(?:去)?|到)|贴(?:出(?:去)?|上去|到)|转发|置顶|下架|上架)"
    r"|(?:替我|帮我|给我|代我)(?:在.{1,15}?上?)?(?:发出去|挂出去|贴出去)"
)
WEATHER_TERMS = re.compile(
    r"天气|气温|降温|升温|晴天|天晴|放晴|转晴|大晴|阴天|多云|阴转晴|大雨|暴雨|中雨|小雨|"
    r"阵雨|雷雨|降雨|降水|雨夹雪|冰雹|大雪|台风|刮风|下(?:大|小|中|暴|雷阵)?[雨雪]"
)
PUBLIC_WEATHER_SOURCE = re.compile(
    r"帖子|原帖|帖文|通知帖|聊天记录|现场消息|积水消息|路况消息"
    r"|(?:邻居|街坊|住户|居民|业主|有人|大家|谁|社区群|小区群).{0,16}"
    r"(?:发了|发过|发的|发布|发帖|拍过|拍到|拍了|反馈|提到|报告|分享|转让|卖过|拼团|发来)"
)


def is_weather_forecast(text):
    """A local listing may report storm damage; it cannot provide a weather forecast."""
    return bool(WEATHER_TERMS.search(text)) and not PUBLIC_WEATHER_SOURCE.search(text)


# 这一步把一句话变成稀疏字典，供训练脚本与运行时共用。可在调试器里试 features("有人转租吗")。
def features(text):
    normalized = unicodedata.normalize("NFKC", text).lower()
    # Respect the boundaries between clauses, so punctuation does not glue two
    # unrelated characters into a learned bigram.
    tokens = re.findall(r"[a-z0-9\u3400-\u9fff]+", normalized)
    values = {}
    for token in tokens:
        # 同一字重复出现会写到同一个键，值不会累加。“转租”同时贡献“转”“租”和相邻的“转租”。
        for char in token:
            values[char] = 0.4
        for index in range(len(token) - 1):
            values[token[index:index + 2]] = 0.8
    # @ 开头的是人工归纳的概念特征，让不同措辞的样本共享信号。具体分类权重还要读训练结果。
    for name, pattern in CONCEPTS.items():
        if pattern.search(normalized):
            values["@" + name] = 1.5
    # Pool positive evidence across related but sparse listing types. Rental
    # and lending share a "listing sought" intent although their nouns differ.
    if any("@" + name in values for name in PUBLIC_SUBJECTS):
        values["@listing_subject"] = 1.5
        if any("@" + name in values for name in ("people", "notice", "history", "neighborhood", "goal")):
            values["@listing_sought"] = 1.5
    return values


# 两个版本的参数从本地文件读入。缓存以函数实参为键，避免每次对话都从磁盘加载。
@lru_cache(maxsize=2)
def _default_model(version="v2"):
    path = MODEL_PATH if version == "v2" else MODEL_PATH.with_name("post_intent_model.json")
    return json.loads(path.read_text(encoding="utf-8"))


def _eligible_features(text):
    # 在打分前排除不适合用帖子回答的请求。不能指望分类器用概率替代隐私判断。
    if (not text.strip() or is_private_request(text) or PRIVATE_FIELDS.search(text)
            or OUTSIDE_SEARCH.search(text) or PUBLISH_COMMAND.search(text) or is_weather_forecast(text)):
        return None
    return features(text)


def _score(vector, model):
    weights = model["weights"]
    # 例如单字特征贡献 0.4 乘它学到的权重。未见过的特征按 0 贡献，最后加偏置 bias。
    margin = model["bias"] + sum(weights.get(token, 0.0) * weight for token, weight in vector.items())
    # 将总分限制在安全数值范围内再做 sigmoid。这个分数只描述查帖意图，无法说明是否真的有匹配帖子。
    return 1 / (1 + math.exp(-max(-60.0, min(60.0, margin))))


def post_score(text, model):
    vector = _eligible_features(text)
    return 0.0 if vector is None else _score(vector, model)


def explicit_peer_lookup(text):
    """A resident names the author type, an existing publication and a read action."""
    author = re.search(r"(?:邻居|街坊|住户|居民|业主|有人|大家).{0,10}(?:写过|分享过|发过|发的|分享的|写的)", text)
    return bool(author and re.search(r"翻翻|翻出来|找给我|帮我找|找一下|搜搜|想看|看原文|原帖", text))


def should_search_posts(text: str) -> bool:
    vector = _eligible_features(text)
    if vector is None:
        return False
    # 有明确借物措辞时有一条直接路径，但押金、退款、账号等内容要排除。
    if re.search(r"能借到|哪里能借|想借一?[个台把件只]", text) and not re.search(
            r"押金|费用|退款|权限|借钱|借款|贷款|能不能发|门禁|钥匙|身份|账号|密码", text):
        return True
    # 调试时先看版本。显式指定 v1 或 v2 时只用对应版本的词法判定和语义补充。
    version = os.environ.get("AGENT_POST_ROUTER_VERSION", "agreement")
    if version in ("v1", "v2"):
        # Keep the two frozen heads replayable during evaluation and rollback.
        model = _default_model(version)
        return _score(vector, model) >= model["threshold"] or semantic_posts(text, version=version)
    if version != "agreement":
        raise ValueError("AGENT_POST_ROUTER_VERSION must be agreement, v1 or v2")
    if explicit_peer_lookup(text):
        return True

    # 默认 agreement 路径分别读取两版参数，各自与自己的阈值比较。只看一份训练报告解释不了所有结果。
    previous, current = _default_model("v1"), _default_model("v2")
    old_vote = _score(vector, previous) >= previous["threshold"]
    new_vote = _score(vector, current) >= current["threshold"]
    # 两票都同意时 or 右侧不会执行。否则把各自的结论传给 post_semantic，决定是否补充判为查帖。
    return (old_vote and new_vote) or semantic_posts(
        text, version="agreement", old_lexical_vote=old_vote, new_lexical_vote=new_vote
    )
