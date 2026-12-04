"""List published policies and resolve a resident's reference to the displayed order."""
import re

from dialogue import no_rule, outcome, preserved


SCOPE = r"(?:(?:我们|咱们|本|这个|这儿的|这里的)?(?:小区|社区)的?|我们这[里儿]|这里|这儿)?"
RULES = r"(?:规则|规定|规矩|政策|须知)"
WHICH = r"(?:都)?(?:有(?:些)?什么|有啥|有哪些|有哪几(?:条|项|个|份))"
OVERVIEW = re.compile(
    r"(?:请问|麻烦问一下|我想知道|能不能说说|能说说)?"
    rf"(?:{SCOPE}{WHICH}{SCOPE}{RULES}|{SCOPE}{RULES}{WHICH}"
    rf"|(?:我想)?(?:看看|看一下|了解一下|了解|列一下|列出){SCOPE}{RULES})"
)
CHOICE = re.compile(
    r"(?:那就|那|我想|我先|请|再)?(?:看看|看一下|看|说说|讲讲|打开|选)?"
    r"第?(?P<number>[一二三四五六七八九两]|[1-9][0-9]?)(?:个|份|篇|条|项)?"
)
NAMED_CHOICE = re.compile(r"(?:我想|再|请)?(?:看看|看|说说|讲讲)?(?P<topic>[\u4e00-\u9fff]{2,12}?)(?:的)?那(?:份|篇|个|条)")
ORDINALS = dict(zip("一二三四五六七八九", range(1, 10)), 两=2)


def catalog_turn(text, memory, profile, context):
    if "answer_policy" not in profile.skills:
        return None
    question = text.strip().rstrip("？?。！!呀啊呢嘛吗吧～~ ")
    prior_choices = memory.get("ruleChoices")
    selection = CHOICE.fullmatch(question) if prior_choices else None
    named = NAMED_CHOICE.fullmatch(question) if prior_choices else None
    if not selection and not named and not OVERVIEW.fullmatch(question):
        return None

    documents = context.list_rules()
    retained = preserved(memory, profile)
    if not documents:
        return no_rule(retained, "我这里还没有能打开的已发布规则。")

    intro = "可以先看看这几份说明："
    reference = None
    if selection:
        number = selection["number"]
        position = int(number) if number.isascii() else ORDINALS[number]
        if position <= len(prior_choices):
            reference = prior_choices[position - 1]
        else:
            intro = f"刚才一共列了 {len(prior_choices)} 份："
    elif named:
        matches = [doc for doc in documents if named["topic"] in doc["title"]
                   and [doc["docId"], doc["version"]] in prior_choices]
        if len(matches) == 1:
            reference = [matches[0]["docId"], matches[0]["version"]]
        else:
            intro = "你指的是哪一份？目前能打开的有："

    if reference is not None:
        # Re-read the publication. A changed version or a reordered list must
        # never make “第二个” open a different document from the one displayed.
        for doc in documents:
            if [doc["docId"], doc["version"]] == reference:
                retained["ruleChoices"] = prior_choices
                return outcome("sources", doc["quote"], retained, citations=[doc], event="faq_answered")
        intro = "刚才那份说明的发布列表有变化，可以从现在这几份里再选："

    titles = []
    for index, document in enumerate(documents, 1):
        title = document["title"]
        if title.startswith("示例") and " · " in title:
            title = title.split(" · ", 1)[1]
        titles.append(f"{index}. {title}")
    answer = "\n".join([intro, *titles, "想看哪份？回我序号，或者点下面的原文。"])
    retained["ruleChoices"] = [[doc["docId"], doc["version"]] for doc in documents]
    return outcome("sources", answer, retained, citations=documents, event="faq_answered")
