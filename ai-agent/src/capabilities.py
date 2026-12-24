"""Skills and workflows the runtime can compose. Profiles select them by name."""

import re

# 这个文件提供注册表。区分三件事会更容易读懂路由，即一句话像哪个业务、助手启用了哪些技能、流程需要哪些技能。
SKILL_ANCHORS = {
    "answer_policy": None,
    "search_offers": re.compile(
        r"饭|菜|菜单|餐食|这份餐|餐费|牛腩|时蔬|青菜|套餐|午饭|晚饭|午餐|晚餐|夜宵|吃什么|有啥吃|好吃的|订餐|订饭|面条|米粉|馄饨|饺子|米线|豆腐|牛肉|排骨"
    ),
    "get_my_orders": re.compile(r"我的订单|订单到哪|订单状态|查订单"),
    "create_draft": re.compile(r"帮我[订定]|我要[订定]|下单|预订"),
}

# SKILLS 的键要和 agent.yaml 对齐。tools 列出技能对应的宿主工具，实际分派见 agentflow 与 TurnContext。
# Tool names executed by the host. A profile only grants the skills it lists.
SKILLS = {
    # 空元组表示无需调用业务工具。单元素元组末尾的逗号不能省，否则 Python 会把它当成一个普通字符串。
    "casual_chat": {"tools": ()},
    "answer_policy": {"tools": ("search_rules",)},
    "search_offers": {"tools": ("offers", "menu_history", "meal_popularity")},
    "search_posts": {"tools": ("visible_posts",)},
    "get_my_orders": {"tools": ("my_orders",)},
    "create_draft": {"tools": ("create_draft",)},
}

# 流程会组合多个技能。load_profile 会检查 requires，dialogue.preserved 则按 memory 选择跨话题保留的订餐字段。
WORKFLOWS = {
    "meal_booking": {
        "requires": ("search_offers", "create_draft"),
        "memory": ("booking", "offerId", "offerTitle", "slot", "qty", "date", "candidateIds",
                   "draftId", "menuFilters", "menuScope"),
    },
}

# 注册完成后，local_turn 可以按流程名找到对应的处理函数。没有启用该流程的助手不会走这条拦截路径。
INTERCEPTORS = {}

# 这里限制的是气泡能带哪些快捷入口。按钮的展示名称不参与模型意图判断或后端鉴权。
ALLOWED_ACTIONS = ("rules", "offers", "contact_admin", "my_orders")


def register_interceptor(name, fn):
    INTERCEPTORS[name] = fn
