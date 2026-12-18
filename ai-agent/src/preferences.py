"""Opt-in structured preferences. Never persist a resident's original utterance."""
import re

from turn_store import digest

CHOICES = {"no_cilantro": "不吃香菜", "light": "偏好清淡", "no_chili": "不吃辣", "vegetarian": "偏好素食"}
PHRASES = {
    "no_cilantro": r"(?:不吃|不要|不加|不喜欢)香菜",
    "light": r"(?:喜欢|爱吃|偏好|想吃|口味)?清淡(?:一点|点|的)?",
    "no_chili": r"(?:不吃|不要|不加|不能吃)辣(?:椒)?",
    "vegetarian": r"(?:偏好素食|吃素|不吃肉|喜欢素菜)",
}


def parse_items(text):
    """All clauses must resolve to allowed tags, including when replacing a list."""
    items = []
    for phrase in re.split(r"[,，、]|以及|还有|并且", text):
        term = re.sub(r"^(?:我|平时|一般|以后)*", "", phrase)
        key = next((k for k, pattern in PHRASES.items() if re.fullmatch(pattern, term)), None)
        if not key:
            return []
        if key not in items:
            items.append(key)
    return items


class Preferences:
    def __init__(self, store, profile, community, member, replay=False):
        self.store = store
        self.key = digest("food-v1", profile.id, community, member)
        self.replay = replay
        self.change = None

    def read(self):
        with self.store.transaction() as run:
            rows = run("SELECT name FROM food_preferences WHERE owner=?", (self.key,)).fetchall()
        return [key for key in CHOICES if (key,) in rows]

    def stage(self, items, replace=True):
        if not set(items) <= CHOICES.keys():
            raise ValueError("未知偏好")
        if not self.replay:
            self.change = (replace, tuple(set(items)))

    def save(self, run):
        if self.change is None:
            return
        replace, items = self.change
        # Conversation leases don't cover edits from another chat. Serialize the
        # delete and inserts per resident, even when no preference row exists yet.
        if self.store.pg:
            run("SELECT pg_advisory_xact_lock(?)", (int(self.key[:15], 16),))
        if replace:
            run("DELETE FROM food_preferences WHERE owner=?", (self.key,))
        for item in items:
            run("INSERT INTO food_preferences(owner,name) VALUES(?,?) ON CONFLICT DO NOTHING",
                (self.key, item))

    def commit(self):
        if self.change is not None:
            with self.store.transaction() as run:
                self.save(run)
            self.change = None

    def command(self, text):
        normalized = re.sub(r"\s", "", text).rstrip("。！!")
        if re.fullmatch(r"(?:查看|看看|查询)?我的(?:饮食|口味)?偏好(?:是什么|有哪些)?[？?]*", normalized):
            values = self.read()
            return "已保存：" + "、".join(CHOICES[k] for k in values) + "。" if values else "还没有保存饮食偏好。"
        if re.search(r"[？?]", normalized) and re.search(r"偏好|记住", normalized):
            return "没有更改偏好。可以点“我的偏好”查看或修改。"
        if re.fullmatch(r"(?:请)?(?:忘掉|忘记|删除|清空)(?:我的)?(?:饮食|口味)?偏好", normalized):
            self.stage([])
            return "这是已处理的请求，偏好没有再次更改。" if self.replay else "已清空你的饮食偏好。"
        save = re.fullmatch(r"(?:请)?(?:帮我)?(记住|将我的偏好改为)[：:,，]?(.*)", normalized)
        if not save:
            # A statement is not consent. Leave short menu filters to the meal skill.
            if normalized.startswith(("我不吃", "我喜欢", "我平时", "我偏好", "平时喜欢")):
                items = parse_items(normalized)
                if items:
                    labels = "、".join(CHOICES[k] for k in items)
                    return f"还没有保存这次提到的口味。想让我以后推荐时参考，可以说“记住{labels}”，或点“我的偏好”设置。"
            return None
        items = parse_items(save[2])
        if not items:
            return "这次没有保存。目前能记住的口味有：" + "、".join(CHOICES.values()) + "。"
        replace = save[1] == "将我的偏好改为"
        self.stage(items, replace=replace)
        if self.replay:
            return "这是已处理的请求，偏好没有再次更改。"
        prefix = "偏好已改为：" if replace else "记住了："
        return prefix + "、".join(CHOICES[k] for k in items) + "。以后推荐时会参考。说“清空我的偏好”就能删除。"


def personalize(rows, preferences):
    # Titles alone are weak evidence. Never promise that a dish is allergen-free.
    if not preferences:
        return rows, ""
    avoid = []
    if "no_cilantro" in preferences:
        avoid.append("香菜|芫荽")
    if "no_chili" in preferences:
        avoid.append("辣|剁椒|小米椒|麻婆")
    if "vegetarian" in preferences:
        avoid.append("肉|排骨|牛腩|鸡腿|鱼|虾|猪|鸭|羊|牛肉")
    candidates = [row for row in rows if not any(re.search(p, row["title"]) for p in avoid)]

    def priority(row):
        name = row["title"]
        light = bool(re.search("清蒸|水煮蛋|清炒|清淡|时蔬|白灼|蔬菜", name))
        veg = bool(re.search("素|时蔬|蔬菜|青菜", name))
        return int("light" in preferences and light) + int("vegetarian" in preferences and veg)

    labels = "、".join(CHOICES[k] for k in preferences)
    note = f"按你保存的“{labels}”参考菜名筛选，配料和做法请再向供餐人确认。"
    return sorted(candidates, key=priority, reverse=True), note
