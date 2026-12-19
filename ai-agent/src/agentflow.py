"""LangGraph workflow. Business steps are attached only when the profile enables them."""
import re
from time import monotonic
from typing import Annotated, Any, TypedDict

from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from casual_chat import Chat, Lookup, match_topic
from dialogue import (
    local_turn, menu_browse_request, model_fallback, post_request, no_rule, outcome, preserved, reply, supported_request, visibility_topic,
)
from rule_catalog import TOPIC_OVERVIEW, catalog_turn, direct_rule_match, unbound_reference
from knowledge import MAX_RESULTS
from meal_skill import (
    ABANDON, book_turn, confirm_turn, guard_omitted_booking, menu_period_turn, named_menu_reply, offers_turn, orders_turn,
)
from menu_scope import MORE, menu_detail, menu_scope_followup
from post_search import is_post_time_followup, refine_post_question
from post_skill import posts_turn
from meal_popularity import popularity_route, popularity_turn
from listing_intent import listing_route
from planner import (
    BOOKING, CONFIRM, MENU_ORDINAL, ModelUnavailable, MockPlanner, Plan, authoritative_intent, booking_followup,
    gate_intent, is_private_request,
)
from agent_profile import load_profile


PEER_LISTING = re.compile(r"帖子|原帖|转让帖|求购帖|发过|卖过|有(?:没有)?人|邻居|住户|街坊")
REFERENCE_KEYS = ("postQuery", "ruleChoices", "rulePosition", "ruleOffset", "chatBrand", "menuPeriod",
                  "mealPopularity", "listing")
TURN_WINDOW = ChatPromptTemplate.from_messages([
    MessagesPlaceholder("history", n_messages=1),
    ("human", "{question}"),
])


class TurnInput(TypedDict):
    text: str
    memory: dict
    context: Any


class Turn(TurnInput, total=False):
    messages: Annotated[list[BaseMessage], add_messages]
    chat: Chat
    menu_title: str
    ranked_title: str
    popularity: dict
    listing: dict
    plan: Plan
    model_deadline: float
    previous_draft: str | None
    preface: str
    forget_booking: bool
    reply: dict


def reference_slots(memory):
    return {key: memory[key] for key in REFERENCE_KEYS if key in memory}


def open_window(state):
    """Rehydrate the last assistant's references, never its stale quotes or raw chat."""
    memory = state["memory"]
    slots = reference_slots(memory)
    history = [AIMessage(content="", additional_kwargs=slots)] if slots else []
    messages = TURN_WINDOW.format_messages(history=history, question=state["text"])
    # Booking state is independent of the one-turn reference window.
    return {"messages": messages, "memory": {k: v for k, v in memory.items() if k not in REFERENCE_KEYS}}


def build_flow(planner=None, profile=None, *, verify_direct_match=False):
    profile = profile if profile is not None else load_profile(None)
    planner = planner if planner is not None else MockPlanner()
    if getattr(planner, "profile", None) is None:
        planner.profile = profile

    def policy(state):
        hits = state["context"].search_rules(state["text"])[:MAX_RESULTS]
        memory = preserved(state["memory"], profile)
        if hits:
            try:
                remaining = state["model_deadline"] - monotonic()
                if remaining <= 0:
                    return model_fallback(memory)
                # All paths revalidate the published excerpt below.
                if not verify_direct_match and direct_rule_match(state["text"], hits):
                    index = 0
                else:
                    index = planner.evidence_index(state["text"], hits, timeout=remaining)
            except ModelUnavailable:
                return model_fallback(memory)
            if 0 <= index < len(hits):
                chosen = {k: hits[index][k] for k in ("docId", "version", "section", "title", "quote")}
                generate = getattr(state["context"], "generate", None)
                # Evidence selection and the optional on-device rewrite share a
                # deadline. A slow planner must not cost a second full timeout.
                response = (generate(state["text"], chosen["quote"], budget=state["model_deadline"] - monotonic())
                            if generate else chosen["quote"])
                current = state["context"].search_rules(state["text"])
                if any(all(hit.get(k) == v for k, v in chosen.items()) for hit in current):
                    return outcome("sources", response, memory, citations=[chosen], event="faq_answered")
        topics = profile.lexicon.topic_features(state["text"])
        for topic, message in profile.missing_evidence.items():
            if topic in topics:
                return no_rule(memory, message)
        if not hits:
            for hint in profile.unanswered_hints:
                if any(term in state["text"] for term in hint["terms"]):
                    return no_rule(memory, hint["reply"])
        return no_rule(memory)

    def decide(text, memory):
        # An explicit selection or a price/stock question about the displayed menu
        # refers to its live offer IDs. Revalidate those IDs in the meal workflow.
        if memory.get("candidateIds") and not ABANDON.search(text) and not PEER_LISTING.search(text):
            if "search_offers" in profile.skills and menu_detail(text, memory):
                return {"plan": Plan(intent="offers")}
            if "meal_booking" in profile.workflows and named_menu_reply(text, memory):
                local = local_turn(text, memory, profile)
                if local is not None:
                    return local
        # A short continuation of an active menu is more specific than a post classifier hit.
        if ("search_offers" in profile.skills and (MORE.fullmatch(text) or menu_scope_followup(text))
                and menu_browse_request(text, memory)):
            return {"plan": Plan(intent="offers")}
        # A dated menu is served by offer history, even if its wording resembles a post search.
        if ("search_offers" in profile.skills and not PEER_LISTING.search(text) and not ABANDON.search(text)
                and re.search(r"菜单|供应过哪些|供应过什么", text)
                and menu_browse_request(text, memory)):
            return {"plan": Plan(intent="offers")}
        # Post discovery is a local, trained route. Neither resident queries nor published
        # posts are sent to the planning provider, including when no evidence is found.
        if post_request(text, profile):
            return {"plan": Plan(intent="posts")}
        if ("search_offers" in profile.skills and not ABANDON.search(text)
                and menu_browse_request(text, memory)):
            return {"plan": Plan(intent="offers")}
        if ("meal_booking" in profile.workflows and MENU_ORDINAL.search(text)
                and booking_followup(text, memory)):
            return {"plan": Plan(intent="book")}
        if "answer_policy" in profile.skills and unbound_reference(text):
            return outcome("clarify", "你指的是哪份说明？可以先发“规则目录”，再按序号查看。",
                           preserved(memory, profile))
        local = local_turn(text, memory, profile)
        if local is not None:
            if local.get("plan") and local["plan"].intent == "rule":
                local["model_deadline"] = monotonic() + getattr(planner, "timeout", 12)
            return local
        deadline = monotonic() + getattr(planner, "timeout", 12)
        authoritative = authoritative_intent(text, profile.lexicon)
        if authoritative is not None:
            decision = gate_intent(Plan(intent=authoritative), profile)
        elif "answer_policy" in profile.skills and TOPIC_OVERVIEW.fullmatch(text):
            decision = Plan(intent="rule")
        elif "meal_booking" in profile.workflows and CONFIRM.search(text):
            decision = gate_intent(Plan(intent="confirm"), profile)
        else:
            try:
                decision = gate_intent(planner.plan(text, memory), profile)
            except ModelUnavailable:
                return {"reply": model_fallback()["reply"]}
            if decision.intent == "book" and not (BOOKING.search(text) or booking_followup(text, memory)):
                decision = Plan(intent="decline", qty=decision.qty, slot=decision.slot)
        return {"plan": decision, "model_deadline": deadline}

    def route(state):
        messages = state["messages"]
        original = messages[-1].text.strip()
        prior = messages[-2].additional_kwargs if len(messages) > 1 else {}
        text = visibility_topic(original)
        memory = state["memory"]
        if not text or is_private_request(text):
            return {"plan": Plan(intent="decline"), "memory": memory}
        text = re.sub(r"([今昨前明])儿(?:个)?", r"\1天", text)
        text = re.sub(r"([这上本])(?:个)?(?:星期|礼拜)", r"\1周", text)
        text = re.sub(r"^(?:先)?(?:不管|不看|别看|不查|不问)(?:热度|排名|排行[榜]?|榜单)了?[，,。 ]*", "", text) or text
        preferences = getattr(state["context"], "preferences", None)
        if preferences is not None and "search_offers" in profile.skills:
            message = preferences.command(text)
            if message:
                return outcome("text", message, memory)
        if "casual_chat" in profile.skills:
            topic = match_topic(text, profile, prior.get("chatBrand"), memory)
            if isinstance(topic, Chat):
                return {"chat": topic}
            if isinstance(topic, Lookup):
                field = "text" if topic.intent == "posts" else "menu_title"
                return {"plan": Plan(intent=topic.intent), field: topic.subject}
        if "search_posts" in profile.skills:
            browse = listing_route(text, prior.get("listing"), state["context"])
            if browse is not None:
                return browse
        if "search_offers" in profile.skills:
            popular = popularity_route(text, prior.get("mealPopularity"), memory, state["context"])
            if popular is not None:
                return popular
        # Check the entire message for privacy first. Only the in-scope clause may reach a tool.
        if ("search_posts" in profile.skills and prior.get("postQuery") == ""
                and is_post_time_followup(text)):
            return outcome("clarify", "这次想按日期找什么帖子？请再说一下要找的东西或房源条件。", memory)
        revised = (refine_post_question(text, prior.get("postQuery"))
                   if "search_posts" in profile.skills else None)
        question, notice, omitted = (revised, "", ()) if revised else supported_request(text, profile, memory)
        decision = None
        if omitted and "meal_booking" in profile.workflows:
            decision = guard_omitted_booking(omitted)
        if decision is None:
            if not question:
                return {"reply": reply("text", notice), "memory": memory}
            if revised:
                decision = {"plan": Plan(intent="posts"), "text": revised}
            elif "search_offers" in profile.skills and not PEER_LISTING.search(question):
                decision = menu_period_turn(question, memory, prior.get("menuPeriod"), state["context"],
                                            can_search_posts="search_posts" in profile.skills)
            if decision is None:
                decision = catalog_turn(question, memory | prior, profile, state["context"])
            if decision is None:
                decision = decide(question, memory)
            if notice:
                decision.setdefault("text", question)
                if "reply" in decision:
                    answer = decision["reply"]
                    decision["reply"] = {**answer, "text": notice + answer["text"]}
                else:
                    decision["preface"] = notice
        if text != original:
            decision.setdefault("text", question)
        decision.setdefault("memory", memory)
        if decision.pop("forget_booking", False):
            decision["memory"] = {}
            decision["previous_draft"] = None
        else:
            decision["previous_draft"] = state["memory"].get("draftId")
        return decision

    def remember(state):
        memory = {} if state.get("forget_booking") else dict(state["memory"])
        preface = state.get("preface")
        answer = state.get("reply")
        if preface and answer and not answer["text"].startswith(preface):
            answer = {**answer, "text": preface + answer["text"]}
        if not state.get("forget_booking") and state.get("previous_draft") and "draftId" not in memory:
            memory["draftId"] = state["previous_draft"]
        message = AIMessage(content=answer["text"], additional_kwargs=reference_slots(memory))
        return {"reply": answer, "memory": memory, "messages": [message]}

    def decline(state):
        return outcome("fallback", profile.fallback, preserved(state["memory"], profile))

    def casual_chat(state):
        chat = state["chat"]
        memory = preserved(state["memory"], profile)
        if chat.brand:
            # A new food topic ends an unfinished selection, never a quoted draft.
            memory = {k: v for k, v in memory.items() if k == "draftId"}
            memory["chatBrand"] = chat.brand
        return outcome("text", chat.text, memory)

    nodes = {"decline": decline}
    if "casual_chat" in profile.skills:
        nodes["casual_chat"] = casual_chat
    if "search_posts" in profile.skills:
        nodes["posts"] = lambda state: posts_turn(state, profile)
    if "answer_policy" in profile.skills:
        nodes["rule"] = policy
    if "search_offers" in profile.skills:
        nodes["offers"] = lambda state: offers_turn(state, profile)
        nodes["meal_popularity"] = lambda state: popularity_turn(state, profile)
    if "get_my_orders" in profile.skills:
        nodes["orders"] = lambda state: orders_turn(state, profile)
    if "meal_booking" in profile.workflows:
        nodes["book"] = lambda state: book_turn(state, profile)
        nodes["confirm"] = lambda state: confirm_turn(state, profile)

    def choose(state):
        if state.get("popularity"):
            return "meal_popularity"
        if state.get("chat"):
            return "casual_chat"
        if state.get("reply"):
            return "remember"
        intent = state["plan"].intent
        return intent if intent in nodes else "decline"

    graph = StateGraph(Turn, input_schema=TurnInput)
    graph.add_node("open_window", open_window)
    graph.add_node("route", route)
    for name, node in nodes.items():
        graph.add_node(name, node)
        graph.add_edge(name, "remember")
    graph.add_node("remember", remember)
    graph.add_edge("remember", END)
    graph.add_edge(START, "open_window")
    graph.add_edge("open_window", "route")
    graph.add_conditional_edges("route", choose, {**{name: name for name in nodes}, "remember": "remember"})
    return graph.compile()
