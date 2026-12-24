"""LangGraph workflow. Business steps are attached only when the profile enables them."""
# 阅读路线｜一次对话在这里如何走完
# 先看文件末尾的连线，再依次读 open_window → route → choose → 某个技能 → remember。
# build_flow 在启动时把步骤连好。收到请求后，调用方用 graph.invoke(...) 执行这一轮。
# 假设上轮查了转租帖，这轮只说“最近七天呢”。先找回上轮查的对象，再替换时间，
# 交给 posts_turn 查询。图会返回回答和下一轮需要的记忆，持久化由调用方负责。
import re
from time import monotonic
from typing import Annotated, Any, TypedDict

# LangChain 在这里组装对话消息。LangGraph 决定这些消息、计划和工具结果按什么顺序流动。
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

# 下面导入的是各业务模块提供的判断函数和执行函数。读主线时先关注它们的返回值即可。
from casual_chat import Chat, Lookup, match_topic
from dialogue import (
    local_turn, menu_browse_request, model_fallback, post_request, no_rule, outcome, preserved, reply, supported_request, visibility_topic,
)
from rule_catalog import TOPIC_OVERVIEW, catalog_turn, direct_rule_match, unbound_reference
from knowledge import MAX_RESULTS
from meal_skill import (
    ABANDON, REVISED_COUNT, STOP_SELECTION, book_turn, compare_menu, confirm_turn, guard_omitted_booking, menu_period_turn,
    SHORT_NUMBER, booking_answer, displayed_booking, named_menu_reply, offers_turn, orders_turn,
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
from order_scope import order_query
from menu_compare import Comparison, compare_displayed


# 例如“邻居卖过这道菜吗”提到了菜，但问的是帖子。先排除这种情况，再把菜名当作菜单选择。
PEER_LISTING = re.compile(r"帖子|原帖|转让帖|求购帖|发过|卖过|有(?:没有)?人|邻居|住户|街坊")
# 这些字段只用来理解紧接着的追问。按顺序代表帖子条件、规则候选和位置、闲聊品牌、
# 菜单时段、餐食热度与帖子列表。草稿号等需要持续保留的信息走另一条路径。
REFERENCE_KEYS = ("postQuery", "ruleChoices", "rulePosition", "ruleOffset", "chatBrand", "menuPeriod",
                  "mealPopularity", "rankedMenu", "listing", "orderScope", "bookingPrompt")
# 模板有两个位置。history 最多放一条带线索的助手消息，question 放本轮用户原话。
# n_messages=1 只限制 history 的长度，本轮问题照常追加。建模板时还没有具体问题。
TURN_WINDOW = ChatPromptTemplate.from_messages([
    MessagesPlaceholder("history", n_messages=1),
    ("human", "{question}"),
])


# TypedDict 描述字典约定有哪些键，运行时仍然用 state["text"] 取值。
# 调用方传入原话、这个会话的记忆、可用工具的上下文。context 把“谁在问、能查什么”带进图。
class TurnInput(TypedDict):
    text: str
    memory: dict
    context: Any


# total=False 允许后续步骤按需添加新键。比如问候可以直接得到 reply，无须先生成 plan。
class Turn(TurnInput, total=False):
    # 节点只返回自己更新的字段。普通键以新值覆盖旧值。messages 通过 add_messages 合并，
    # 通常把新消息追加到末尾，同 ID 的消息则可被更新。因此 remember 只需返回新的一条。
    messages: Annotated[list[BaseMessage], add_messages]
    chat: Chat
    # menu_title 是要去菜单里找的名称，ranked_title / popularity 用于“哪道最火”及其追问。
    menu_title: str
    # chosen_title 只来自住户刚看到的完整菜名。menu_title 则是查菜单时的搜索词。
    chosen_title: str
    ranked_title: str
    rank_reference: dict
    order_scope: dict
    compare: Comparison
    popularity: dict
    # listing 保存按栏目浏览时的日期、栏目和翻页位置，和“查找特定物品”的 postQuery 分开。
    listing: dict
    # plan 表示准备做什么，reply 才是可以展示的结果。model_deadline 记录模型调用的截止时刻。
    plan: Plan
    model_deadline: float
    # 如果中途切换话题，previous_draft 用来找回之前生成的报价。preface 存放要附在回答前的提示。
    previous_draft: str | None
    dismissed_draft: str
    preface: str
    forget_booking: bool
    reply: dict


# 按白名单挑键。比如记忆里同时有 postQuery 和 draftId，这里只返回前者。
def reference_slots(memory):
    return {key: memory[key] for key in REFERENCE_KEYS if key in memory}


# 第一步，把存储层的普通字典恢复成 LangChain 消息，方便后面的 route 统一读取。
def open_window(state):
    """Rehydrate the last assistant's references, never its stale quotes or raw chat."""
    # 跟读时假设 memory = {"postQuery": "卖过猪脚饭", "draftId": "d1"}，用户这轮只说“最近七天呢”。
    memory = state["memory"]
    slots = reference_slots(memory)
    # content 留空，线索放在 additional_kwargs。没有线索就传空列表，避免捏造一条历史发言。
    history = [AIMessage(content="", additional_kwargs=slots)] if slots else []
    # 调用后 messages[0].additional_kwargs 是 {"postQuery": "卖过猪脚饭"}，messages[1] 才装这轮问题。
    messages = TURN_WINDOW.format_messages(history=history, question=state["text"])
    # Booking state is independent of the one-turn reference window.
    # 从常规记忆中移走已经放进消息的短期线索。下一轮能否继续引用，取决于本轮是否重新写入。
    # 如此拆分后，常规 memory 里只剩 {"draftId": "d1"}。下面的 route 会把帖子条件从上一条消息中读出来。
    return {"messages": messages, "memory": {k: v for k, v in memory.items() if k not in REFERENCE_KEYS}}


# 这是造图函数。里面的 policy、decide 等函数可以沿用外层 profile 和 planner，称为闭包。
# 星号后的 verify_direct_match 必须按名称传入。开启时，明显命中的规则也要交给规划器选证。
def build_flow(planner=None, profile=None, *, verify_direct_match=False):
    profile = profile if profile is not None else load_profile(None)
    # 直接调用 build_flow() 使用离线规划器。HTTP 入口可把按环境配置创建好的规划器传进来。
    planner = planner if planner is not None else MockPlanner()
    if getattr(planner, "profile", None) is None:
        planner.profile = profile

    # 当用户问“没勾匿名，谁能看到我的名字？”时，先找小区已发布的候选段落，再选引用。
    def policy(state):
        # [:MAX_RESULTS] 只限制这次选证的候选数。浏览整个规则目录由下面的 catalog_turn 处理。
        hits = state["context"].search_rules(state["text"])[:MAX_RESULTS]
        # preserved 会保留仍在进行的订餐信息，避免用户插问一条规则后需要从头报菜名。
        memory = preserved(state["memory"], profile)
        if hits:
            try:
                # 用单调时钟算剩余秒数。前面识别意图花掉的时间也算在内，系统时间校准不影响这段计时。
                remaining = state["model_deadline"] - monotonic()
                if remaining <= 0:
                    return model_fallback(memory)
                # All paths revalidate the published excerpt below.
                # 明确匹配且允许直取时用第一个候选。其他情况让规划器返回下标，后面统一检查它是否合法。
                if not verify_direct_match and direct_rule_match(state["text"], hits):
                    index = 0
                else:
                    index = planner.evidence_index(state["text"], hits, timeout=remaining)
            except ModelUnavailable:
                return model_fallback(memory)
            # 下标从 0 开始。必须拦住 -1，否则 Python 会把“没有合适证据”解释成列表的最后一项。
            if 0 <= index < len(hits):
                # 只留下能定位原文的字段和摘录。内部检索分数等信息不会跟着引用发到住户端。
                chosen = {k: hits[index][k] for k in ("docId", "version", "section", "title", "quote")}
                generate = getattr(state["context"], "generate", None)
                # Evidence selection and the optional on-device rewrite share a
                # deadline. A slow planner must not cost a second full timeout.
                # 若上下文安装了改写器，给它问题、选中的原文及剩余时间。未安装时直接展示原文。
                response = (generate(state["text"], chosen["quote"], budget=state["model_deadline"] - monotonic())
                            if generate else chosen["quote"])
                # 选证过程中管理员可能撤回或改版。再查一次，必须在同一条结果里同时匹配所有引用字段。
                # 外层 any 表示找到一条即可，内层 all 表示这条记录的每个字段都要相同。
                current = state["context"].search_rules(state["text"])
                if any(all(hit.get(k) == v for k, v in chosen.items()) for hit in current):
                    return outcome("sources", response, memory, citations=[chosen], event="faq_answered")
        # 找不到有效证据时按主题说明缺失内容。只有候选列表本身为空，才尝试按提示词给核实建议。
        topics = profile.lexicon.topic_features(state["text"])
        for topic, message in profile.missing_evidence.items():
            if topic in topics:
                return no_rule(memory, message)
        if not hits:
            for hint in profile.unanswered_hints:
                if any(term in state["text"] for term in hint["terms"]):
                    return no_rule(memory, hint["reply"])
        return no_rule(memory)

    # 这里负责常规意图判断。先处理指代明确的业务，再考虑模型。看到 return 就表示该分支已经决定。
    def decide(text, memory):
        # 规则目录和本轮订餐追问已经优先处理。孤立数字不能触发查帖、续订或确认。
        if "meal_booking" in profile.workflows and SHORT_NUMBER.fullmatch(text):
            if memory.get("draftId") and not memory.get("booking"):
                return outcome("text", "请在确认卡上核对报价。发送数字不会提交订单。", memory)
            return outcome("clarify", "这个数字指什么？选菜可以说「第一个」，份数可以说「一份」。", memory)
        # An explicit selection or a price/stock question about the displayed menu
        # refers to its live offer IDs. Revalidate those IDs in the meal workflow.
        # candidateIds 是刚展示过的菜品编号。例如“第二个多少钱”需要参照原来的展示顺序。
        if (memory.get("candidateIds") or memory.get("relativePrice")) and not ABANDON.search(text) and not PEER_LISTING.search(text):
            if "search_offers" in profile.skills and (compare := compare_menu(text, memory)):
                return compare
            if "search_offers" in profile.skills and menu_detail(text, memory):
                return {"plan": Plan(intent="offers")}
            if "meal_booking" in profile.workflows and named_menu_reply(text, memory):
                local = local_turn(text, memory, profile)
                if local is not None:
                    return local
        # A short continuation of an active menu is more specific than a post classifier hit.
        # “还有呢”要结合菜单上下文才能解释。把这一判断放在查帖分类器前，避免菜单翻页跑到帖子里。
        if ("search_offers" in profile.skills and (MORE.fullmatch(text) or menu_scope_followup(text))
                and menu_browse_request(text, memory)):
            return {"plan": Plan(intent="offers")}
        # 问“昨天供应过什么”需要菜单记录。问“邻居卖过什么”才涉及住户帖。两条路径的数据来源不同。
        # A dated menu is served by offer history, even if its wording resembles a post search.
        if ("search_offers" in profile.skills and not PEER_LISTING.search(text) and not ABANDON.search(text)
                and re.search(r"菜单|供应过哪些|供应过什么", text)
                and menu_browse_request(text, memory)):
            return {"plan": Plan(intent="offers")}
        # Post discovery is a local, trained route. Neither resident queries nor published
        # posts are sent to the planning provider, including when no evidence is found.
        # 此处只决定去查帖，具体读取、过滤、排序发生在 posts_turn。intent 字符串要和 nodes 的键一致。
        if post_request(text, profile):
            return {"plan": Plan(intent="posts")}
        if ("search_offers" in profile.skills and not ABANDON.search(text)
                and menu_browse_request(text, memory)):
            return {"plan": Plan(intent="offers")}
        # “第二个”可能指菜，也可能指某条规则。只有满足订餐追问条件才让它进入预订步骤。
        if ("meal_booking" in profile.workflows and MENU_ORDINAL.search(text)
                and booking_followup(text, memory)):
            return {"plan": Plan(intent="book")}
        if "answer_policy" in profile.skills and unbound_reference(text):
            return outcome("clarify", "你指的是哪份说明？可以先发“规则目录”，再按序号查看。",
                           preserved(memory, profile))
        # local_turn 可能已经给出一句回复，也可能返回后续要执行的计划。None 表示留给下一步判断。
        local = local_turn(text, memory, profile)
        if local is not None:
            if local.get("plan") and local["plan"].intent == "rule":
                local["model_deadline"] = monotonic() + getattr(planner, "timeout", 12)
            return local
        # 模型规划和规则选证共用一个截止时刻。先确定本地可以直接判断的意图，再检查助手是否拥有该能力。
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
                # planner.plan 给出候选计划。gate_intent 再对照当前配置，防止只做售后问答的助手走到订餐节点。
                decision = gate_intent(planner.plan(text, memory), profile)
            except ModelUnavailable:
                return {"reply": model_fallback()["reply"]}
            # 再查一次原话和订餐上下文。即使模型猜测用户要订，也要能找到下单表达或正在进行的选择。
            if decision.intent == "book" and not (BOOKING.search(text) or booking_followup(text, memory)):
                decision = Plan(intent="decline", qty=decision.qty, slot=decision.slot)
        return {"plan": decision, "model_deadline": deadline}

    # 路由入口。读懂这一步的诀窍是区分 original（用户原话）、text（规范化问法）和 question（可处理部分）。
    def route(state):
        messages = state["messages"]
        # [-1] 取最后一条，即用户问题。只有窗口里有两条消息时，[-2] 才是上轮助手留下的线索。
        original = messages[-1].text.strip()
        prior = messages[-2].additional_kwargs if len(messages) > 1 else {}
        # 把询问自己留言可见范围的说法归到相应主题。先检查整句的隐私边界，再做下面的拆句和工具选择。
        text = visibility_topic(original)
        memory = state["memory"]
        if not text or is_private_request(text):
            return {"plan": Plan(intent="decline"), "memory": memory}
        # 把“昨儿个”“上个礼拜”换成后续规则认识的“昨天”“上周”。明确不看排名时，去掉句首的旧话题。
        text = re.sub(r"([今昨前明])儿(?:个)?", r"\1天", text)
        text = re.sub(r"([这上本])(?:个)?(?:星期|礼拜)", r"\1周", text)
        # 先按整句校验隐私，再允许放弃本次未提交草稿并执行一个独立的只读查询。
        if (memory.get("draftId") or memory.get("booking")) and "meal_booking" in profile.workflows:
            parts = re.split(r"[，,。]+", text, maxsplit=1)
            if len(parts) == 2 and STOP_SELECTION.fullmatch(parts[0].strip()):
                request = parts[1].strip()
                decision = None
                if "get_my_orders" in profile.skills and "订单" in request:
                    decision = order_query(request, None, state["context"])
                    if decision is None and authoritative_intent(request) == "orders":
                        decision = {"plan": Plan(intent="orders")}
                elif "search_offers" in profile.skills and menu_browse_request(request, {}):
                    decision = {"plan": Plan(intent="offers")}
                if decision and "plan" in decision:
                    result = {**decision, "text": request, "memory": {}, "preface": "这次先不订了。\n"}
                    if memory.get("draftId"):
                        result.update(dismissed_draft=memory["draftId"], preface="已收起刚才的草稿，已提交的订单不受影响。\n")
                    return result
        # “我要 + 完整菜名”是对卡片的直接回答。在闲聊、查帖和模型分类之前核对整句话。
        if "meal_booking" in profile.workflows and (choice := displayed_booking(text, memory)):
            return {**choice, "previous_draft": memory.get("draftId")}
        if memory.get("booking") and "meal_booking" in profile.workflows:
            corrected = REVISED_COUNT.fullmatch(text)
            if corrected:
                text = corrected[1]
            # 补份数、餐次和选菜在通用分类器之前处理，引用只活一轮，换话题后不再猜测数字。
            if answer := booking_answer(text, memory, prior.get("bookingPrompt")):
                return {**answer, "previous_draft": memory.get("draftId")}
            # “不订那两份了，我要看昨天的销量”只允许继续只读查榜。
            parts = re.split(r"[，,。]+", text, maxsplit=1)
            if (len(parts) == 2 and STOP_SELECTION.fullmatch(parts[0]) and not memory.get("draftId")
                    and "search_offers" in profile.skills):
                query = re.sub(r"^(?:我)?(?:想|要)?(?:看|查)(?:一下)?", "", parts[1].strip())
                rank = popularity_route(query, None, {}, state["context"])
                if rank and rank.get("popularity"):
                    return {**rank, "text": query, "memory": {}, "preface": "好的，这次先不订了。"}
        if ("meal_booking" in profile.workflows and STOP_SELECTION.fullmatch(text)
                and any(memory.get(k) for k in ("booking", "offerId", "candidateIds", "draftId"))):
            # 清理本轮选择，历史回执仍可核对。没有任何取消订单或修改库存的权限。
            if memory.get("draftId"):
                return outcome("text", "已结束这次预订。已提交的订单不受影响，可在「我的订单」核对。",
                               dismissedDraftId=memory["draftId"])
            return outcome("text", "好的，这次预订先到这里。")
        text = re.sub(r"^(?:先)?(?:不管|不看|别看|不查|不问)(?:销量|热度|人气|排名|排行榜?|榜单)"
                      r"(?:排行榜?|榜单?)?了?[，,。 ]*", "", text) or text
        # “记住我不吃香菜”是管理偏好的命令。能处理就直接回复，避免把它当成马上搜菜的请求。
        preferences = getattr(state["context"], "preferences", None)
        if preferences is not None and "search_offers" in profile.skills:
            message = preferences.command(text)
            if message:
                return outcome("text", message, memory)
        # Chat 表示已能闲聊回复。Lookup 表示需要继续查数据，例如从品牌闲聊转到“有邻居发过拼单吗”。
        if "get_my_orders" in profile.skills:
            order = order_query(text, prior.get("orderScope"), state["context"])
            if order is not None:
                return order
        if "casual_chat" in profile.skills:
            topic = match_topic(text, profile, prior.get("chatBrand"), memory)
            if isinstance(topic, Chat):
                return {"chat": topic}
            if isinstance(topic, Lookup):
                # 查帖用 subject 更新检索问题。查菜把它放在 menu_title，供菜单节点按名称过滤。
                field = "text" if topic.intent == "posts" else "menu_title"
                return {"plan": Plan(intent=topic.intent), field: topic.subject}
        if "search_posts" in profile.skills:
            # 例如“昨天有哪些闲置”先看能否按栏目浏览。后续“还有吗”可以利用 listing 找到翻页位置。
            browse = listing_route(text, prior.get("listing"), state["context"])
            if browse is not None:
                return browse
        if "search_offers" in profile.skills:
            # “大家最近爱吃什么”要用聚合结果。上轮的 mealPopularity 帮助解释本轮只变更时间的问法。
            popular = popularity_route(text, prior.get("mealPopularity"), memory, state["context"],
                                       ranked_menu=prior.get("rankedMenu"))
            if popular is not None:
                return popular
            # 涉及比较对象的短问句要先用已展示菜单校验，再做通用能力判断。
            if compared := compare_displayed(text, memory):
                return compared
        # Check the entire message for privacy first. Only the in-scope clause may reach a tool.
        # 空串表示缺少可安全沿用的查帖条件，和从未留下 postQuery 的情况不同。仅有时间时请用户补充对象。
        if ("search_posts" in profile.skills and prior.get("postQuery") == ""
                and is_post_time_followup(text)):
            return outcome("clarify", "这次想按日期找什么帖子？请再说一下要找的东西或房源条件。", memory)
        # 尝试用上轮帖子条件补齐本轮短句。如果能补齐，就可以跳过通用拆句，直接按新条件查帖。
        revised = (refine_post_question(text, prior.get("postQuery"))
                   if "search_posts" in profile.skills else None)
        # 三个值分别是可回答的问题、需要说明的能力限制、被分离出去的语句。
        question, notice, omitted = (revised, "", ()) if revised else supported_request(text, profile, memory)
        decision = None
        # 被分离的部分也可能含有订餐要求。先检查，防止只执行半句话就误建草稿。
        if omitted and "meal_booking" in profile.workflows:
            decision = guard_omitted_booking(omitted)
        if decision is None:
            if not question:
                return {"reply": reply("text", notice), "memory": memory}
            # 沿用刚才的例子，revised 得到“最近七天卖过猪脚饭”。下一步把这个完整问题放到 state["text"]。
            if revised:
                decision = {"plan": Plan(intent="posts"), "text": revised}
            # 先处理“明天早上呢”这类餐次承接，再看“第二条呢”这类目录承接，最后才用通用意图判断。
            elif "search_offers" in profile.skills and not PEER_LISTING.search(question):
                decision = menu_period_turn(question, memory, prior.get("menuPeriod"), state["context"],
                                            can_search_posts="search_posts" in profile.skills)
            if decision is None:
                # 字典的 | 会创建合并结果，同名键取右侧的值。这里只让目录逻辑临时看到上轮线索。
                decision = catalog_turn(question, memory | prior, profile, state["context"])
            if decision is None:
                decision = decide(question, memory)
            # 已经有答复就直接加提示。还得等技能查完时，先存 preface，交由 remember 拼接。
            if notice:
                decision.setdefault("text", question)
                if "reply" in decision:
                    answer = decision["reply"]
                    decision["reply"] = {**answer, "text": notice + answer["text"]}
                else:
                    decision["preface"] = notice
        # setdefault 只在键不存在时写入。这样保住前面为查帖等任务专门改写过的问题。
        if text != original:
            decision.setdefault("text", question)
        decision.setdefault("memory", memory)
        # pop 取出并移除这个控制标志。明确放弃时清掉旧选择，也不再向后传原来的草稿号。
        if decision.pop("forget_booking", False):
            decision["memory"] = {}
            decision["previous_draft"] = None
        else:
            decision["previous_draft"] = state["memory"].get("draftId")
        return decision

    # 所有分支在这里收尾。复制一份记忆再修改，避免原地改变传入的 state。
    def remember(state):
        memory = {} if state.get("forget_booking") else dict(state["memory"])
        preface = state.get("preface")
        answer = state.get("reply")
        if dismissed := state.get("dismissed_draft"):
            if answer["kind"] in ("offers", "orders", "text"):
                answer = {**answer, "dismissedDraftId": dismissed}
            else:
                # 查询要求补充信息时也要让旧卡片和记忆保持一致。
                answer = reply("text", answer["text"], dismissedDraftId=dismissed)
        # 若路由阶段已加过这段提示就跳过，防止同一段文字在气泡里出现两次。
        if preface and answer and not answer["text"].startswith(preface):
            answer = {**answer, "text": preface + answer["text"]}
        # 例如先生成报价再咨询公约，公约节点没有新草稿时可保留旧编号。显式放弃或已有新编号时不补回。
        if not state.get("forget_booking") and state.get("previous_draft") and "draftId" not in memory:
            memory["draftId"] = state["previous_draft"]
        # 面向用户的结构化 reply、后续使用的 memory，以及图内的消息列表各有用途。这里没有直接写数据库。
        message = AIMessage(content=answer["text"], additional_kwargs=reference_slots(memory))
        return {"reply": answer, "memory": memory, "messages": [message]}

    # 当前助手不支持该意图时，使用它自己的 fallback 文案，并有选择地保留订餐进度。
    def decline(state):
        return outcome("fallback", profile.fallback, preserved(state["memory"], profile))

    # 闲聊没有查询结果卡片。提到新品牌时只延续已有草稿号和新品牌，供“那附近有吗”这类追问使用。
    def casual_chat(state):
        chat = state["chat"]
        memory = preserved(state["memory"], profile)
        if chat.brand:
            # A new food topic ends an unfinished selection, never a quoted draft.
            memory = {k: v for k, v in memory.items() if k == "draftId"}
            memory["chatBrand"] = chat.brand
        return outcome("text", chat.text, memory)

    # 下面开始组装图。每个配置只注册自己能运行的节点。lambda 把需要 profile 的函数适配为只接收 state 的节点。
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
    # 预订是一个需要多步协作的流程。启用后同时安装选餐与确认引导，最终提交仍需用户操作。
    if "meal_booking" in profile.workflows:
        nodes["book"] = lambda state: book_turn(state, profile)
        nodes["confirm"] = lambda state: confirm_turn(state, profile)

    # 这是条件边的选择函数，只返回下一站的名称。已经带 reply 的结果可以直接去 remember。
    def choose(state):
        if state.get("popularity"):
            return "meal_popularity"
        if state.get("chat"):
            return "casual_chat"
        if state.get("reply"):
            return "remember"
        # 如果计划给出的节点未注册，统一走 decline。这样未知意图也有出口。
        intent = state["plan"].intent
        return intent if intent in nodes else "decline"

    # StateGraph 是图的构造器。Turn 描述内部状态，input_schema 限定调用时从外部接收的字段。
    # 建议第一次调试只看 state 的 text、plan、memory、reply 四个键。不要把含住户委托信息的 context 整体打印出来。
    graph = StateGraph(Turn, input_schema=TurnInput)
    graph.add_node("open_window", open_window)
    graph.add_node("route", route)
    # 这个循环在建图时逐个登记可选技能。一次对话只沿 choose 选中的分支运行。
    for name, node in nodes.items():
        graph.add_node(name, node)
        graph.add_edge(name, "remember")
    graph.add_node("remember", remember)
    graph.add_edge("remember", END)
    # 实际执行顺序从 START 的出边开始读，和上面登记函数的先后顺序无关。
    graph.add_edge(START, "open_window")
    graph.add_edge("open_window", "route")
    # 把 choose 的返回值对应到节点名。字典里的 ** 展开所有技能，再加上直接收尾的 remember。
    graph.add_conditional_edges("route", choose, {**{name: name for name in nodes}, "remember": "remember"})
    # compile 返回可重复使用的图。运行时可以在 route、choose、remember 依次打断点观察 state 的变化。
    return graph.compile()
