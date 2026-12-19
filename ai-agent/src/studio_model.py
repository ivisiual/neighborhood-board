"""Cloud features exclusive to the local workbench."""
from typing import Literal

from pydantic import BaseModel, ConfigDict

from meal_skill import menu_overview, slot_label, yuan
from meal_popularity import MENU_HINT
from planner import ModelUnavailable, meal_slot
from post_search import POST_LEAD


# 这些模型声明允许返回的布局选项。调试编排时让模型选择模板，把填价格和余量的步骤留给本地代码。
class MenuLayout(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    opening: Literal["现在可以订这几道：", "找到 {count} 个可订选项：", "目前可订的餐食如下："]
    item: Literal["{title} · {price} 元/份", "{title} · {price} 元/份 · 余 {stock} 份",
                  "{slot} · {title} · {price} 元/份 · 余 {stock} 份"]
    closing: Literal["想订哪道？告诉我餐别和份数就好。", "可以接着问某道菜的余量，也可以告诉我想订哪道、哪一餐和几份。"]


class PostLayout(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    opening: Literal["找到 {count} 条相关帖子。", "可以先看看下面的邻里消息。", "有邻居发过相关信息。"]
    closing: Literal["点开原帖可以看详情。", "最新情况请以原帖为准，可以先在帖子里留言确认。"]


class PopularityLayout(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    next_step: Literal["想换个时间看看？可以问「上周呢」或「昨天呢」。",
                       "想按餐次看，可以接着问「那午餐呢」或「那晚餐呢」。",
                       "想知道哪些还能订？可以问「今天有什么饭」。"]


class BrowseLayout(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    next_step: Literal["想看别的日期，可以接着问「昨天呢」。", "可以点开原帖，先确认物品是否还在。",
                       "想拼哪一单？请先查看原帖里的时间和参与方式。", "可以点开原帖看详情。"]


# 从 Lab._chat 看调用条件。进入这里时业务工具已经查完，本函数只能调整适合展示的现有回复。
def compose_lookup(planner, skill, text, answer, budget, *, popularity=None, listing=None):
    """The model arranges placeholders. Only local data can fill them, in tool order."""
    if budget <= 0:
        return "本轮已达到模型调用时限，保留查询结果"
    rows = answer.get("offers")
    refs = answer.get("postReferences")
    body = answer["text"]
    # 仅对符合预期格式的回答选择模板。保留专门给筛选、空结果等场景编写的提示。
    if skill == "search_offers" and rows and body.endswith(menu_overview(rows)):
        schema = MenuLayout
        payload = {"kind": "offers", "count": len(rows), "slot": meal_slot(text)}
        prompt = "为可订菜单编排简短回复。指定餐次时突出单价和余量，跨餐次时标明餐别。保留占位符。"
    elif skill == "search_posts" and listing and refs:
        schema = BrowseLayout
        payload = {"category": listing["category"], "count": len(refs), "dated": bool(listing["start"])}
        prompt = "为已列出的邻里帖子选一句最有用的后续建议。idle 是闲置物品，sams 是拼单。只选匹配该类别的建议。"
    elif skill == "search_posts" and refs and body.startswith(POST_LEAD + "\n"):
        schema = PostLayout
        payload = {"kind": "posts", "count": len(refs), "rental": "租" in text}
        prompt = "为邻里帖子选择引导和下一步。租房问题提醒通过原帖确认最新情况，保留占位符。"
    elif skill == "meal_popularity" and popularity and body.endswith(MENU_HINT):
        schema = PopularityLayout
        payload = {"kind": skill, "slot": popularity["slot"], "has_leader": bool(popularity.get("leader"))}
        prompt = "为餐食热度查询选择追问建议。没有榜首时优先引导查可订菜单，指定餐次时可换日期，未指定时可按餐次细看。排名和依据由本地保留。"
    else:
        return "本轮由本地流程处理，没有需要云端编排的查询结果"
    try:
        # 传给模型的是选择模板所需的概况。若调用失败则保留先前的本地答复。
        layout = planner.call_tool("compose_lookup", prompt, payload, schema, budget)
    except ModelUnavailable:
        # The planner recorded this failed request. Preserve the original local response.
        return None
    # 还要检查建议是否符合实际栏目。即使模型返回合法的选项，也可能把拼单建议给了闲置用户。
    if isinstance(layout, BrowseLayout):
        suggestion = layout.next_step
        if (("物品" in suggestion and listing["category"] != "idle")
                or ("拼" in suggestion and listing["category"] != "sams")):
            suggestion = "可以点开原帖看详情。"
        answer["text"] = body + "\n" + suggestion
        return None
    if isinstance(layout, PopularityLayout):
        # Strict tool schemas reject embedded line breaks in enum literals.
        # 排行文字和换行在本地拼接，既保留已核实的名次，也避免把换行嵌在模型工具的枚举值里。
        answer["text"] = body.removesuffix(MENU_HINT).rstrip() + "\n" + layout.next_step
        return None
    opening = layout.opening.format(count=payload["count"])
    if isinstance(layout, MenuLayout):
        prefix = body.removesuffix(menu_overview(rows))
        # 按原有卡片顺序填入每份价格、库存和餐别。界面引用的数据与这段文字来自同一组工具结果。
        lines = [layout.item.format(title=row["title"], price=yuan(row["unitPriceFen"]),
                                    stock=row["remainingQty"], slot=slot_label(row)) for row in rows]
        answer["text"] = prefix + "\n".join([opening, *lines, layout.closing])
    else:
        answer["text"] = opening + body.removeprefix(POST_LEAD) + "\n" + layout.closing
    return None


# 直接聊天单独解析模型返回。只拼接助手消息的文字部分，未完成或空响应交给上层处理。
def parse_chat(data):
    if data.get("status") != "completed":
        raise ValueError("Incomplete response")
    text = "\n".join(part["text"] for item in data["output"]
                     if item.get("type") == "message" and item.get("role") == "assistant"
                     for part in item["content"] if part.get("type") == "output_text")
    if not text.strip():
        raise ValueError("Empty response")
    return text


def direct_chat(planner, sessions, session, text):
    """Explicit raw chat. Never mix the agent's context or credentials into the messages."""
    # 这个模式会发送用户原话和最近的直接聊天记录。调试时用虚构例子，不要填住户资料或凭证。
    previous = sessions.get(session, [])
    messages = [*previous, {"role": "user", "content": text}]
    request = {
        "model": planner.model, "store": False, "max_output_tokens": 1024,
        "instructions": "你正在邻里集的模型直聊窗口。用用户的语言简洁回答。你无法访问社区数据或执行业务操作，不要编造查询结果。",
        "input": messages,
    }
    try:
        reply = planner.run_response("direct_chat", request, {"turns": len(previous) // 2 + 1}, parse_chat)
    except ModelUnavailable:
        return {"kind": "fallback", "text": "模型没有返回完整答复，请查看「模型调用」后重试。", "citations": []}
    # 成功才保存最近六条消息，也就是最多三轮问答。这份记录与 Agent 的 memory 分开。
    sessions[session] = [*messages, {"role": "assistant", "content": reply}][-6:]
    sessions.move_to_end(session)
    if len(sessions) > 64:
        sessions.popitem(last=False)
    return {"kind": "text", "text": reply, "citations": []}
