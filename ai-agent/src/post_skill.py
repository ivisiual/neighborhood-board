"""Ground resident answers in the delegated community's visible posts for this turn."""

from datetime import date

from agenttools import ToolError
from dialogue import outcome, preserved
from listing_browse import browse_listings
from menu_scope import local_today
from planner import is_private_request
from post_search import answer_posts, is_historical_question, post_subject, post_window


# 这里把“查到哪些帖子”和“如何组织文字”分开。抓取失败和确实没有结果要说两种不同的话。
def search_post_evidence(question, tools):
    if is_private_request(question):
        return "我只能查本小区公开的帖子内容。", []
    today = local_today(tools)
    # 先算需要向前读到哪一天。实际匹配时 answer_posts 还会用完整问题判断时间、主题和状态。
    since, _ = post_window(question, today)
    try:
        # tools 是本轮委托的工具。正式链路依次经过 TurnContext、JavaTools、post_source.visible_posts。
        rows = tools.visible_posts(history=is_historical_question(question), since=since)
    except ToolError as error:
        # Incomplete pagination or an unavailable upstream cannot establish absence.
        # Authorization failures propagate so the resident client can refresh access.
        # 权限等错误继续交给上层处理。上游异常时不能拿不完整的数据回答“没人发过”。
        if error.status < 500:
            raise
        return "这会儿没能读到完整的本小区帖子，暂时无法确认。请稍后再查。", []
    return answer_posts(question, rows, today=today)


# 同一个帖子节点有两条路径。按栏目翻页用 listing，具体找某件闲置物品等问题走主题检索。
def posts_turn(state, profile):
    memory = preserved(state["memory"], profile)
    if scope := state.get("listing"):
        start = date.fromisoformat(scope["start"]) if scope["start"] else None
        page = browse_listings(state["context"], scope["category"], start, date.fromisoformat(scope["end"]),
                               offset=scope["offset"], group=scope.get("group"), item=scope.get("item"),
                               excluded=scope.get("excluded", ()), open_only=scope.get("openOnly", False))
        # 记住栏目、日期、页位置等信息，便于区分“下一页”和“换个栏目”。
        memory["listing"] = {**scope, "more": page.more, "suggested": page.suggested}
        return outcome("text", page.text, memory, **({"postReferences": page.refs} if page.refs else {}))
    question = state["text"]
    # 即使只改了时间也重新读取可见帖子。上轮展示过的帖子可能已被删除或不再可见。
    text, references = search_post_evidence(question, state["context"])
    # Keep only a nonidentifying, normalized topic. The empty marker lets a date-only
    # follow-up ask for clarification when retaining the original wording is unsafe.
    # 只保留可复用的检索主题。空串表示之前查过帖但无法安全保留主题，和从未查帖有区别。
    memory["postQuery"] = post_subject(question) or ""
    # 帖子详情引用用 postReferences。规则知识走另一套 citations，两种跳转目标不同。
    fields = {"postReferences": references} if references else {}
    return outcome("text", text, memory, **fields)
