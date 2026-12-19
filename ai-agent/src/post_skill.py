"""Ground resident answers in the delegated community's visible posts for this turn."""

from datetime import date

from agenttools import ToolError
from dialogue import outcome, preserved
from listing_browse import browse_listings
from menu_scope import local_today
from planner import is_private_request
from post_search import answer_posts, is_historical_question, post_subject, post_window


def search_post_evidence(question, tools):
    if is_private_request(question):
        return "我只能查本小区公开的帖子内容。", []
    today = local_today(tools)
    since, _ = post_window(question, today)
    try:
        rows = tools.visible_posts(history=is_historical_question(question), since=since)
    except ToolError as error:
        # Incomplete pagination or an unavailable upstream cannot establish absence.
        # Authorization failures propagate so the resident client can refresh access.
        if error.status < 500:
            raise
        return "这会儿没能读到完整的本小区帖子，暂时无法确认。请稍后再查。", []
    return answer_posts(question, rows, today=today)


def posts_turn(state, profile):
    memory = preserved(state["memory"], profile)
    if scope := state.get("listing"):
        start = date.fromisoformat(scope["start"]) if scope["start"] else None
        page = browse_listings(state["context"], scope["category"], start,
                               date.fromisoformat(scope["end"]), offset=scope["offset"])
        memory["listing"] = {**scope, "more": page.more, "suggested": page.suggested}
        return outcome("text", page.text, memory, **({"postReferences": page.refs} if page.refs else {}))
    question = state["text"]
    text, references = search_post_evidence(question, state["context"])
    # Keep only a nonidentifying, normalized topic. The empty marker lets a date-only
    # follow-up ask for clarification when retaining the original wording is unsafe.
    memory["postQuery"] = post_subject(question) or ""
    fields = {"postReferences": references} if references else {}
    return outcome("text", text, memory, **fields)
