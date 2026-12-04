"""LangGraph workflow. Business steps are attached only when the profile enables them."""
from time import monotonic
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from dialogue import (
    local_turn, menu_browse_request, model_fallback, no_rule, outcome, preserved, reply, supported_request, visibility_topic,
)
from rule_catalog import catalog_turn
from meal_skill import (
    ABANDON, book_turn, confirm_turn, guard_omitted_booking, menu_scope_followup, offers_turn, orders_turn,
)
from planner import (
    BOOKING, CONFIRM, MENU_ORDINAL, ModelUnavailable, MockPlanner, Plan, authoritative_intent, booking_followup,
    gate_intent, is_private_request,
)
from agent_profile import load_profile


class Turn(TypedDict, total=False):
    text: str
    memory: dict
    context: Any
    plan: Plan
    model_deadline: float
    previous_draft: str | None
    preface: str
    forget_booking: bool
    reply: dict


def build_flow(planner=None, profile=None):
    profile = profile if profile is not None else load_profile(None)
    planner = planner if planner is not None else MockPlanner()
    if getattr(planner, "profile", None) is None:
        planner.profile = profile

    def policy(state):
        hits = state["context"].search_rules(state["text"])[:4]
        memory = preserved(state["memory"], profile)
        if hits:
            try:
                remaining = state["model_deadline"] - monotonic()
                if remaining <= 0:
                    return model_fallback(memory)
                index = planner.evidence_index(state["text"], hits, timeout=remaining)
            except ModelUnavailable:
                return model_fallback(memory)
            if 0 <= index < len(hits):
                chosen = {k: hits[index][k] for k in ("docId", "version", "section", "title", "quote")}
                current = state["context"].search_rules(state["text"])
                if any(all(hit.get(k) == v for k, v in chosen.items()) for hit in current):
                    return outcome("sources", chosen["quote"], memory, citations=[chosen], event="faq_answered")
        topics = profile.lexicon.topic_features(state["text"])
        for topic, message in profile.missing_evidence.items():
            if topic in topics:
                return no_rule(memory, message)
        return no_rule(memory)

    def decide(text, memory):
        browsing = memory.get("candidateIds") or memory.get("menuScope") or memory.get("menuFilters")
        if "search_offers" in profile.skills and not ABANDON.search(text):
            if menu_browse_request(text, memory) or (browsing and not memory.get("booking")
                                                     and menu_scope_followup(text)):
                return {"plan": Plan(intent="offers")}
        if ("meal_booking" in profile.workflows and MENU_ORDINAL.search(text)
                and booking_followup(text, memory)):
            return {"plan": Plan(intent="book")}
        local = local_turn(text, memory, profile)
        if local is not None:
            if local.get("plan") and local["plan"].intent == "rule":
                local["model_deadline"] = monotonic() + getattr(planner, "timeout", 12)
            return local
        deadline = monotonic() + getattr(planner, "timeout", 12)
        authoritative = authoritative_intent(text, profile.lexicon)
        if authoritative is not None:
            decision = gate_intent(Plan(intent=authoritative), profile)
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
        original = state["text"].strip()
        text = visibility_topic(original)
        # An ordinal belongs to the last overview. Intervening turns expire it,
        # while the active booking follows its existing memory rules.
        memory = state["memory"]
        if "ruleChoices" in memory:
            memory = {key: value for key, value in memory.items() if key != "ruleChoices"}
        if not text or is_private_request(text):
            return {"plan": Plan(intent="decline"), "memory": memory}
        # Check the entire message for privacy first. Only the in-scope clause may reach a tool.
        question, notice, omitted = supported_request(text, profile, memory)
        decision = None
        if omitted and "meal_booking" in profile.workflows:
            decision = guard_omitted_booking(omitted)
        if decision is None:
            if not question:
                return {"reply": reply("text", notice), "memory": memory}
            decision = catalog_turn(question, state["memory"], profile, state["context"])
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
        if state.get("forget_booking"):
            return {"memory": {}}
        updates = {}
        memory = state["memory"]
        preface = state.get("preface")
        answer = state.get("reply")
        if preface and answer and not answer["text"].startswith(preface):
            updates["reply"] = {**answer, "text": preface + answer["text"]}
        if state.get("previous_draft") and "draftId" not in memory:
            updates["memory"] = {**memory, "draftId": state["previous_draft"]}
        return updates

    def decline(state):
        return outcome("fallback", profile.fallback, preserved(state["memory"], profile))

    nodes = {"decline": decline}
    if "answer_policy" in profile.skills:
        nodes["rule"] = policy
    if "search_offers" in profile.skills:
        nodes["offers"] = lambda state: offers_turn(state, profile)
    if "get_my_orders" in profile.skills:
        nodes["orders"] = lambda state: orders_turn(state, profile)
    if "meal_booking" in profile.workflows:
        nodes["book"] = lambda state: book_turn(state, profile)
        nodes["confirm"] = lambda state: confirm_turn(state, profile)

    def choose(state):
        if state.get("reply"):
            return END
        intent = state["plan"].intent
        return intent if intent in nodes else "decline"

    graph = StateGraph(Turn)
    graph.add_node("route", route)
    for name, node in nodes.items():
        graph.add_node(name, node)
        graph.add_edge(name, "remember")
    graph.add_node("remember", remember)
    graph.add_edge("remember", END)
    graph.add_edge(START, "route")
    graph.add_conditional_edges("route", choose, {**{name: name for name in nodes}, END: END})
    return graph.compile()
