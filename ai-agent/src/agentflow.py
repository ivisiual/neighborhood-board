"""LangGraph workflow for resident help, live lookups and booking drafts."""
import re
from collections.abc import Callable
from time import monotonic
from datetime import date, datetime, timedelta
from typing import Any, TypedDict
from zoneinfo import ZoneInfo

from langgraph.graph import END, START, StateGraph

from planner import (
    BOOKING, CONFIRM, ModelUnavailable, MockPlanner, NUMBERS, Plan,
    authoritative_intent, booking_followup, is_private_request, meal_slot, quantity,
)


class Turn(TypedDict, total=False):
    text: str
    memory: dict
    context: Any
    plan: Plan
    model_deadline: float
    previous_draft: str | None
    reply: dict


def reply(kind, text, **fields):
    return {"kind": kind, "text": text, "citations": [], **fields}


def outcome(kind, text, memory=None, **fields):
    return {"reply": reply(kind, text, **fields), "memory": memory or {}}


def fallback():
    return outcome("fallback", "助手暂时无法取得依据。你可以查看规则原文、打开餐食列表或联系管理员。")


def service_date(text: str, ctx: Any) -> str | None:
    explicit = re.search(r"\b(\d{4}-\d{2}-\d{2})(?!\d)", text, re.ASCII)
    if explicit:
        try:
            return date.fromisoformat(explicit[1]).isoformat()
        except ValueError:
            return "invalid"
    clock: Callable[[], date] | None = getattr(ctx, "today", None)
    today = clock() if callable(clock) else datetime.now(ZoneInfo("Asia/Shanghai")).date()
    if any(word in text for word in ("明天", "明晚", "明早", "明日")):
        return (today + timedelta(days=1)).isoformat()
    if any(word in text for word in ("今天", "今晚", "今早", "今日")):
        return today.isoformat()
    return None


def visible_offers(rows, slot, day):
    return [row for row in rows if row["remainingQty"] > 0
            and (not slot or slot in row["slots"]) and (not day or day == row["serviceDate"])]


def selected_offer(text, rows, memory):
    named = [row for row in rows if row["title"] in text or row["offerId"] == text.strip()]
    if named:
        return named
    match = re.search(r"第([一二两三四五六七八九十\d]+)[个份项种道款]", text)
    if text.count("第") > 1:
        return []
    if match:
        token = match[1]
        index = NUMBERS.get(token, int(token) if token.isdecimal() and len(token) <= 3 else 0)
        ids = memory.get("candidateIds", [])
        if 0 < index <= len(ids):
            return [row for row in rows if row["offerId"] == ids[index - 1]]
        return []
    # Keep a previous dish only while completing its slots. An unknown new dish
    # should produce a fresh choice rather than a draft for yesterday's selection.
    if not re.fullmatch(r"(?:我要|就要|来|选|改成|要|那就|订)?[零一二两三四五六七八九十0-9午晚餐饭上中今天明日年月号份碗.、，,和共 \-]+[吧呀。！!]?", text.strip()):
        return []
    return [row for row in rows if row["offerId"] == memory.get("offerId")]


def book(state):
    text, ctx = state["text"], state["context"]
    old = state["memory"]
    plan = state["plan"]
    # The model cannot invent an order quantity or slot. Require evidence from this turn or memory.
    explicit_qty, explicit_slot = quantity(text), meal_slot(text)
    if plan.qty is not None and explicit_qty != plan.qty:
        return outcome("clarify", "请用「两份」或「2 份」这样的格式告诉我份数。", old)
    qty = explicit_qty if explicit_qty is not None else old.get("qty")
    slot = explicit_slot or old.get("slot")
    day = service_date(text, ctx) or old.get("date")
    memory: dict[str, Any] = {"booking": True, **{k: v for k, v in (("qty", qty), ("slot", slot), ("date", day)) if v is not None}}
    if qty is not None and not 1 <= qty <= 5:
        memory = {**old, **memory}
        memory.pop("qty", None)
        return outcome("clarify", "每单可订 1 至 5 份，请重新选择整数份数。", memory)
    if day == "invalid":
        memory.pop("date", None)
        return outcome("clarify", "请提供有效的供餐日期。", memory)
    rows = visible_offers(ctx.offers(), slot, day)
    # Candidate positions always refer to the original list, even when stock changes.
    selected = selected_offer(text, rows, old)
    if len(selected) != 1:
        choices = selected or rows
        if not choices:
            return outcome("offers", "当前条件下没有可预订餐食，请返回餐食列表重新选择。", offers=[])
        choices = choices[:10]
        memory["candidateIds"] = [row["offerId"] for row in choices]
        return outcome("clarify", "请选择要预订的菜品和供餐日期，可回复候选序号，例如「第一个」。",
                       memory, offers=choices)
    offer = selected[0]
    memory.update(offerId=offer["offerId"], date=offer["serviceDate"])
    if not slot and len(offer["slots"]) == 1:
        slot = offer["slots"][0]
    if slot:
        memory["slot"] = slot
    if not slot:
        return outcome("clarify", "你要订午餐还是晚餐？", memory)
    if qty is None:
        return outcome("clarify", f"你想订几份{offer['title']}？每单可选 1 至 5 份。", memory)
    if qty > offer["remainingQty"]:
        memory.pop("qty", None)
        return outcome("clarify", f"当前还可订 {offer['remainingQty']} 份，请重新选择份数。", memory)
    draft = ctx.create_draft(offer["offerId"], slot, qty)
    return outcome("draft", "请核对以下报价和取餐信息，线下结算。点击小程序确认卡才会提交订单。",
                   {"draftId": draft["draftId"]}, draft=draft)


def build_flow(planner=None):
    planner = planner if planner is not None else MockPlanner()

    def decide(state):
        text = state["text"].strip()
        if not text or is_private_request(text):
            return {"plan": Plan(intent="decline")}
        if re.search(r"(?:不要|不用|先不|不想)再?(?:预?订|下单|这)|^算了[。！!]?$|^取消(?:预订)?[。！!]?$", text):
            return {"plan": Plan(intent="decline")}
        authoritative = authoritative_intent(text)
        if authoritative is not None:
            return {"plan": Plan(intent=authoritative)}
        if CONFIRM.search(text) or ("确认" in text and "下单" in text):
            return {"plan": Plan(intent="confirm")}
        deadline = monotonic() + getattr(planner, "timeout", 12)
        try:
            decision = planner.plan(text, state["memory"])
        except ModelUnavailable:
            return {"reply": fallback()["reply"]}
        # Queries cannot become a draft solely because of an untrusted model decision.
        if decision.intent == "book" and not (BOOKING.search(text) or booking_followup(text, state["memory"])):
            decision = Plan(intent="decline")
        return {"plan": decision, "model_deadline": deadline}

    def rule(state):
        hits = state["context"].search_rules(state["text"])[:4]
        if hits:
            try:
                remaining = state["model_deadline"] - monotonic()
                if remaining <= 0:
                    return fallback()
                index = planner.evidence_index(state["text"], hits, timeout=remaining)
            except ModelUnavailable:
                return fallback()
            if 0 <= index < len(hits):
                chosen = {k: hits[index][k] for k in ("docId", "version", "section", "title", "quote")}
                # A rule may be withdrawn while the model selects its citation.
                current = state["context"].search_rules(state["text"])
                if any(all(hit.get(k) == v for k, v in chosen.items()) for hit in current):
                    return outcome("sources", chosen["quote"], citations=[chosen], event="faq_answered")
        return outcome("fallback", "已发布的小区规则里没有找到足够依据，请查看规则原文或联系管理员。",
                       event="faq_unanswered")

    def offers(state):
        rows = visible_offers(state["context"].offers(), meal_slot(state["text"]),
                              service_date(state["text"], state["context"]))[:10]
        if not rows:
            return outcome("offers", "当前条件下没有可订餐食。", offers=[])
        return outcome("offers", "这些餐食当前可订，可以告诉我菜名、餐别和份数。",
                       {"candidateIds": [o["offerId"] for o in rows]}, offers=rows)

    def orders(state):
        rows = state["context"].my_orders()
        return outcome("orders", "以下是你的订单。" if rows else "当前没有查到你的订单。", orders=rows)

    def confirm(state):
        return outcome("text", "请在小程序确认卡上核对金额并点击「确认提交订单」。你也可以到「我的订单」查询结果。",
                       state["memory"] if state["memory"].get("draftId") else {})

    def route(state):
        return {**decide(state), "previous_draft": state["memory"].get("draftId")}

    def remember(state):
        memory = state["memory"]
        if state.get("previous_draft") and "draftId" not in memory:
            return {"memory": {**memory, "draftId": state["previous_draft"]}}
        return {}

    graph = StateGraph(Turn)
    graph.add_node("route", route)
    for name, node in {"rule": rule, "offers": offers, "book": book, "orders": orders, "confirm": confirm,
                       "decline": lambda state: outcome("fallback", "可以咨询本小区规则、查询本人的订单或选购餐食。")}.items():
        graph.add_node(name, node)
        graph.add_edge(name, "remember")
    graph.add_node("remember", remember)
    graph.add_edge("remember", END)
    graph.add_edge(START, "route")
    graph.add_conditional_edges("route", lambda state: END if state.get("reply") else state["plan"].intent,
                                {name: name for name in ("rule", "offers", "book", "orders", "confirm", "decline", END)})
    return graph.compile()
