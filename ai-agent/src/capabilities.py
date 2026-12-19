"""Skills and workflows the runtime can compose. Profiles select them by name."""

import re

SKILL_ANCHORS = {
    "answer_policy": None,
    "search_offers": re.compile(
        r"饭|菜|菜单|餐食|这份餐|餐费|牛腩|时蔬|青菜|套餐|午饭|晚饭|午餐|晚餐|夜宵|吃什么|有啥吃|好吃的|订餐|订饭|面条|米粉|馄饨|饺子|米线|豆腐|牛肉|排骨"
    ),
    "get_my_orders": re.compile(r"我的订单|订单到哪|订单状态|查订单"),
    "create_draft": re.compile(r"帮我[订定]|我要[订定]|下单|预订"),
}

# Tool names executed by the host. A profile only grants the skills it lists.
SKILLS = {
    "casual_chat": {"tools": ()},
    "answer_policy": {"tools": ("search_rules",)},
    "search_offers": {"tools": ("offers", "menu_history", "meal_popularity")},
    "search_posts": {"tools": ("visible_posts",)},
    "get_my_orders": {"tools": ("my_orders",)},
    "create_draft": {"tools": ("create_draft",)},
}

WORKFLOWS = {
    "meal_booking": {
        "requires": ("search_offers", "create_draft"),
        "memory": ("booking", "offerId", "slot", "qty", "date", "candidateIds", "draftId", "menuFilters", "menuScope"),
    },
}

INTERCEPTORS = {}

ALLOWED_ACTIONS = ("rules", "offers", "contact_admin", "my_orders")


def register_interceptor(name, fn):
    INTERCEPTORS[name] = fn
