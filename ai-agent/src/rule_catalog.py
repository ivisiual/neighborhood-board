"""List published policies and resolve a resident's reference to the displayed order."""
import re

from dialogue import no_rule, outcome, preserved
from knowledge import MAX_RESULTS


# 阅读路线｜“社区规则”要看已发布文档目录，“迟到怎么办”才按主题检索。先看 catalog_turn 如何分开这两种输入。
SCOPE = r"(?:(?:我们|咱们|本|这个|这儿的|这里的)?(?:小区|社区)的?|我们这[里儿]|这里|这儿)?"
RULES = r"(?:规则|规定|规矩|政策|须知)"
WHICH = r"(?:都)?(?:有(?:些)?什么|有啥|有哪些|有哪几(?:条|项|个|份))"
OVERVIEW = re.compile(
    r"(?:请问|麻烦问一下|我想知道|能不能说说|能说说)?"
    rf"(?:{SCOPE}{WHICH}{SCOPE}{RULES}|{SCOPE}{RULES}{WHICH}"
    rf"|(?:我想)?(?:看看|看一下|了解一下|了解|列一下|列出)?{SCOPE}{RULES}(?:目录|列表|一览)?)"
)
# 选项支持序号或相对位置。step 用来表示上一个或下一个，number 用来记录用户说出的序号。
CHOICE = re.compile(
    r"(?:那就|那|我想|我先|请|再|帮我)?(?:看看|看一下|看|说说|讲讲|打开|选)?"
    r"(?:第?(?P<number>[一二三四五六七八九]?十[一二三四五六七八九]?|[一二三四五六七八九两]|[1-9][0-9]{0,3})"
    r"(?:个|份|篇|条|项)?|(?P<step>上|下)一?(?:个|份|篇|条|项))"
    r"(?:讲了什么|说了什么|是什么|的内容)?"
)
NAMED_CHOICE = re.compile(r"(?:我想|再|请)?(?:看看|看|说说|讲讲)?(?P<topic>[\u4e00-\u9fff]{2,12}?)(?:的)?那(?:份|篇|个|条)")
ORDINALS = dict(zip("一二三四五六七八九", range(1, 10)), 两=2)
# “下一页”改变整页起点，“下一条”移动当前选择。两者更新的记忆字段不同。
PAGE = re.compile(r"(?:再看|看看|看|翻到)?(?P<step>上一页|下一页|下一批|还有哪些|还有|更多规则)")


TOPIC_OVERVIEW = re.compile(rf"(?P<topic>.+?)(?:的)?{WHICH}{RULES}[？?。！! ]*")


# 仅给住户展示时去掉示例前缀，引用仍要留原始标题供知识库复核。
def display_title(title):
    if title.startswith("示例") and " · " in title:
        return title.split(" · ", 1)[1]
    return title


# 选证前判断能否直接采用第一条。如果多个章节同名，或者目标不是首项，就不能仅凭标题跳过规划器。
def direct_rule_match(text, hits):
    """Only bypass model selection for an unambiguous, top-ranked heading or guide."""
    question = text.strip().rstrip("？?。！! ")
    if not hits or not question:
        return False
    exact = [i for i, hit in enumerate(hits) if hit["section"].rstrip("？?。！! ") == question]
    if exact:
        return exact == [0]
    overview = TOPIC_OVERVIEW.fullmatch(question)
    if not overview or display_title(hits[0]["title"]) != overview["topic"]:
        return False
    return all(hit["docId"] == hits[0]["docId"] for hit in hits)


# 单独一句“第二条”没有对应目录时应请住户澄清，避免给这个序号随便配上一份资料。
def unbound_reference(text):
    """An orphaned ordinal is not evidence for a fresh knowledge search."""
    question = re.sub(r"\s+", "", text).rstrip("？?。！!呀啊呢嘛吗吧～~")
    return bool(CHOICE.fullmatch(question) and re.search(r"条|篇|项", question))


# 住户看到的编号从 1 起。相对移动用当前绝对位置加减一，中文“十二”分成一个十和两个一。
def choice_position(selection, current):
    if selection["step"]:
        return current + (1 if selection["step"] == "下" else -1)
    number = selection["number"]
    if number.isascii():
        return int(number)
    if "十" in number:
        tens, units = number.split("十")
        return ORDINALS.get(tens, 1) * 10 + ORDINALS.get(units, 0)
    return ORDINALS[number]


# 没有命中目录相关问法时返回 None 给后续路由。能直接回答时返回 outcome，不走通用规则检索节点。
def catalog_turn(text, memory, profile, context):
    if "answer_policy" not in profile.skills:
        return None
    question = text.strip().rstrip("？?。！!呀啊呢嘛吗吧～~ ")
    # 上次保存的是按展示顺序排列的文档号和版本。没有候选时，不要把单独数字强行解释为选规则。
    prior_choices = memory.get("ruleChoices")
    selection = CHOICE.fullmatch(re.sub(r"\s+", "", question)) if prior_choices else None
    if selection and question.endswith("份") and "第" not in question and not selection["step"]:
        # “两份” can complete a paused booking; “第二份” selects a publication.
        selection = None
    named = NAMED_CHOICE.fullmatch(question) if prior_choices else None
    page = PAGE.fullmatch(question) if prior_choices else None
    if not selection and not named and not page and not OVERVIEW.fullmatch(question):
        return None

    # 插问规则时允许保留真正进行中的订餐。目录偏移从 0 开始，第二页首项的展示序号是 5。
    retained = preserved(memory, profile)
    intro = "可以先看看这几份说明："
    old_offset = memory.get("ruleOffset", 0)
    offset = old_offset if selection or named or page else 0
    if page:
        delta = -MAX_RESULTS if page["step"] == "上一页" else MAX_RESULTS
        offset = max(0, old_offset + delta)
    reference = jump = None
    # 例子是从首页直接问“第五条”。(5-1)//4 得到页号 1，offset 为 4，页内下标为 0。
    if selection:
        position = choice_position(selection, memory.get("rulePosition", offset))
        if offset < position <= offset + len(prior_choices):
            reference = prior_choices[position - offset - 1]
        elif position > 0 and (position - 1) // MAX_RESULTS != offset // MAX_RESULTS:
            offset = (position - 1) // MAX_RESULTS * MAX_RESULTS
            jump = position - offset - 1
        else:
            intro = "刚才的目录里没有这个序号。可以从这里选："

    # Read one extra opening passage to decide whether to advertise another page.
    # The wire contract permits only MAX_RESULTS citations in any single reply.
    # 按目标页、旧页、首页的顺序去重尝试。取五条只展示四条，第五条用于判断能否继续翻页。
    for offset in dict.fromkeys((offset, old_offset, 0)):
        rows = context.list_rules(offset=offset, limit=MAX_RESULTS + 1)
        if rows:
            break
        reference = jump = named = None
        intro = "这一页没有更多说明了，目前可以看："
    # 这个 else 属于 for。所有尝试都没碰到 break，才表示没有可展示的已发布文档。
    else:
        return no_rule(retained, "我这里还没有能打开的已发布规则。")
    documents = rows[:MAX_RESULTS]
    retained["ruleOffset"] = offset
    # 用本轮新查到的 ID 和版本重建候选。越页跳转要用新页的列表核对位置，不能沿用原来的四条。
    current_choices = [[doc["docId"], doc["version"]] for doc in documents]
    if jump is not None:
        if jump < len(documents):
            prior_choices = current_choices
            reference = current_choices[jump]
        else:
            intro = "目前没有这个序号。可以从这里选："
    # 按名称追问时，当前页与上次列表里都要有它。多个标题都符合就先澄清。
    if named:
        matches = [doc for doc in documents if named["topic"] in doc["title"]
                   and [doc["docId"], doc["version"]] in prior_choices]
        if len(matches) == 1:
            reference = [matches[0]["docId"], matches[0]["version"]]
        else:
            intro = "你指的是哪一份？目前能打开的有："

    # 上次显示的第二条可能已撤回。按 ID 和版本找原来的资料，不能直接拿新列表第二条充当旧答案。
    if reference is not None:
        # Re-read the publication. A changed version or a reordered list must
        # never make “第二个” open a different document from the one displayed.
        for doc in documents:
            if [doc["docId"], doc["version"]] == reference:
                retained["ruleChoices"] = prior_choices
                retained["rulePosition"] = offset + prior_choices.index(reference) + 1
                return outcome("sources", doc["quote"], retained, citations=[doc], event="faq_answered")
        intro = "刚才那份说明的发布列表有变化，可以从现在这几份里再选："

    titles = []
    # enumerate 从 offset + 1 开始，第二页因此显示 5、6、7、8，便于继续用绝对序号追问。
    for index, document in enumerate(documents, offset + 1):
        title = display_title(document["title"])
        titles.append(f"{index}. {title}")
    hint = "回复序号或点开原文。"
    if len(rows) > MAX_RESULTS:
        hint += "回复“下一页”看更多规则。"
    if offset:
        hint += "回复“上一页”返回。"
    answer = "\n".join([intro, *titles, hint])
    # 把可供下轮引用的编号和版本留在记忆里。正文按需重查，避免把过时的规则长期带在聊天中。
    retained["ruleChoices"] = current_choices
    return outcome("sources", answer, retained, citations=documents, event="faq_answered")
