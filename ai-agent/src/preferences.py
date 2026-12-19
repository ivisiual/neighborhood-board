"""Opt-in structured preferences. Never persist a resident's original utterance."""
# 阅读路线｜从 command 到 personalize 的一次偏好处理。command 判断是否同意保存，stage / save 安排写入，personalize 用来筛菜。
# 试着比较“我不吃香菜”“记住我不吃香菜”“将我的偏好改为清淡”，三句话触发的写入行为各不相同。
import re

from turn_store import digest

# CHOICES 的键是数据库使用的稳定标签，值是住户看到的中文。长期偏好只保留标签，不保存整句对话。
CHOICES = {"no_cilantro": "不吃香菜", "light": "偏好清淡", "no_chili": "不吃辣", "vegetarian": "偏好素食"}
# PHRASES 把多种说法归为同一个标签。正则里的 (?:...) 用于分组，| 分隔可选表达。
PHRASES = {
    "no_cilantro": r"(?:不吃|不要|不加|不喜欢)香菜",
    "light": r"(?:喜欢|爱吃|偏好|想吃|口味)?清淡(?:一点|点|的)?",
    "no_chili": r"(?:不吃|不要|不加|不能吃)辣(?:椒)?",
    "vegetarian": r"(?:偏好素食|吃素|不吃肉|喜欢素菜)",
}


# 把完整的偏好列表翻译成标签。只要其中有一项无法识别，就整组退回，避免误删或误记。
def parse_items(text):
    """All clauses must resolve to allowed tags, including when replacing a list."""
    # 先预测一下结果，再在调试器里对照。parse_items("我不吃香菜，平时喜欢清淡一点") 得到 ["no_cilantro", "light"]。
    items = []
    # 先按常见列举词分段，再去掉每段开头的口头语。^ 表示从开头匹配，避免把句子中间的字也删掉。
    for phrase in re.split(r"[,，、]|以及|还有|并且", text):
        term = re.sub(r"^(?:我|平时|一般|以后)*", "", phrase)
        # next 取首个整段匹配的标签，找不到就用 None。fullmatch 要求整段能解释，避免把部分意思存成偏好。
        key = next((k for k, pattern in PHRASES.items() if re.fullmatch(pattern, term)), None)
        # “清淡、少糖”中少糖尚不支持，所以整条返回空列表。这样替换已有列表时不会悄悄漏掉一半内容。
        if not key:
            return []
        # 同一个标签只添加一次，并保留第一次出现的顺序，便于按用户的说法回复。
        if key not in items:
            items.append(key)
    return items


# 一个实例代表当前请求的偏好读写状态。store 是存储对象，replay 表示当前消息是已处理请求的重试。
class Preferences:
    def __init__(self, store, profile, community, member, replay=False):
        self.store = store
        # 键包含版本、助手、小区和住户，刻意省略会话号。同一身份换个会话仍能读取，换小区或助手就会隔离。
        self.key = digest("food-v1", profile.id, community, member)
        self.replay = replay
        # None 表示没有写入计划。它和“计划把已有偏好全部清空”不同，后者会记录为 (True, ())。
        self.change = None

    # 读取已经提交的偏好。这里没有把还在 change 里的待写内容合并进来。
    def read(self):
        with self.store.transaction() as run:
            # (self.key,) 是只有一个元素的元组，逗号不能省略。问号占位符交给数据库驱动绑定参数。
            rows = run("SELECT name FROM food_preferences WHERE owner=?", (self.key,)).fetchall()
        # SELECT 只取一列，所以每行是 (标签,)。按 CHOICES 的顺序输出，还能过滤掉当前版本不认识的标签。
        return [key for key in CHOICES if (key,) in rows]

    # 先暂存改动，等本轮请求处理成功再写库。replace=True 会替换整组，False 只追加。
    def stage(self, items, replace=True):
        # 集合的 <= 表示“是右侧的子集”。来自聊天、页面等渠道的标签都必须在允许范围内。
        if not set(items) <= CHOICES.keys():
            raise ValueError("未知偏好")
        # 处理重放时不再安排写入，防止旧消息的网络重试覆盖用户刚刚修改的新偏好。
        if not self.replay:
            self.change = (replace, tuple(set(items)))

    # run 是调用方事务里执行 SQL 的函数。住户 API 可在 TurnStore.finish 中把偏好与会话结果放在同一事务。
    def save(self, run):
        if self.change is None:
            return
        replace, items = self.change
        # Conversation leases don't cover edits from another chat. Serialize the
        # delete and inserts per resident, even when no preference row exists yet.
        # 两个会话可以同时修改同一人的偏好。PostgreSQL 分支把键的一部分转成整数作事务锁，事务结束就释放。
        if self.store.pg:
            run("SELECT pg_advisory_xact_lock(?)", (int(self.key[:15], 16),))
        # 替换时先删旧标签再逐项插入。若 items 为空，循环不会执行，这正是“清空”的做法。
        if replace:
            run("DELETE FROM food_preferences WHERE owner=?", (self.key,))
        # 追加时遇到已存在的同名标签就跳过。因此两次“记住我不吃辣”不会产生两行相同记录。
        for item in items:
            run("INSERT INTO food_preferences(owner,name) VALUES(?,?) ON CONFLICT DO NOTHING",
                (self.key, item))

    # 需要单独提交的调用方走这里。成功退出事务后才重置 change，出现异常时不会提前丢掉待写计划。
    def commit(self):
        if self.change is not None:
            with self.store.transaction() as run:
                self.save(run)
            self.change = None

    # command 返回字符串表示此句已处理。返回 None 表示留给其他技能，例如只想筛选这一顿的菜。
    def command(self, text):
        # 去掉空白和尾部语气标点，但保留问号，因为“可以记住吗？”不能直接当成写入指令。
        normalized = re.sub(r"\s", "", text).rstrip("。！!")
        # 先处理明确的查看请求，否则“我的偏好有哪些？”会误入下面的疑问句保护。
        if re.fullmatch(r"(?:查看|看看|查询)?我的(?:饮食|口味)?偏好(?:是什么|有哪些)?[？?]*", normalized):
            values = self.read()
            return "已保存：" + "、".join(CHOICES[k] for k in values) + "。" if values else "还没有保存饮食偏好。"
        if re.search(r"[？?]", normalized) and re.search(r"偏好|记住", normalized):
            return "没有更改偏好。可以点“我的偏好”查看或修改。"
        # 只有整句明确要求清空时才安排删除。stage([]) 使用默认的替换语义。
        if re.fullmatch(r"(?:请)?(?:忘掉|忘记|删除|清空)(?:我的)?(?:饮食|口味)?偏好", normalized):
            self.stage([])
            return "这是已处理的请求，偏好没有再次更改。" if self.replay else "已清空你的饮食偏好。"
        # 两个捕获组分别取出操作词和偏好内容。比如“记住：不吃辣”的第一组是“记住”，第二组是“不吃辣”。
        save = re.fullmatch(r"(?:请)?(?:帮我)?(记住|将我的偏好改为)[：:,，]?(.*)", normalized)
        if not save:
            # A statement is not consent. Leave short menu filters to the meal skill.
            # 仅描述口味时，可以提醒如何保存，这个分支没有调用 stage。
            if normalized.startswith(("我不吃", "我喜欢", "我平时", "我偏好", "平时喜欢")):
                items = parse_items(normalized)
                if items:
                    labels = "、".join(CHOICES[k] for k in items)
                    return f"还没有保存这次提到的口味。想让我以后推荐时参考，可以说“记住{labels}”，或点“我的偏好”设置。"
            return None
        # save[2] 等同于 save.group(2)。先验证所有内容再决定写入，解析失败不会删除已保存的偏好。
        items = parse_items(save[2])
        if not items:
            return "这次没有保存。目前能记住的口味有：" + "、".join(CHOICES.values()) + "。"
        # 已有“不吃辣”时，“记住清淡”会得到两项。“将我的偏好改为清淡”最终只保留清淡。
        replace = save[1] == "将我的偏好改为"
        self.stage(items, replace=replace)
        if self.replay:
            return "这是已处理的请求，偏好没有再次更改。"
        prefix = "偏好已改为：" if replace else "记住了："
        return prefix + "、".join(CHOICES[k] for k in items) + "。以后推荐时会参考。说“清空我的偏好”就能删除。"


# 输入是菜单行列表和偏好标签列表，输出是筛选排序后的列表及一段说明，调用方可以分别展示。
def personalize(rows, preferences):
    # Titles alone are weak evidence. Never promise that a dish is allergen-free.
    if not preferences:
        return rows, ""
    # 先拼出需要避开的菜名模式。菜名信息有限，不能据此承诺具体配料或制作过程。
    avoid = []
    if "no_cilantro" in preferences:
        avoid.append("香菜|芫荽")
    if "no_chili" in preferences:
        avoid.append("辣|剁椒|小米椒|麻婆")
    if "vegetarian" in preferences:
        avoid.append("肉|排骨|牛腩|鸡腿|鱼|虾|猪|鸭|羊|牛肉")
    # any 表示只要命中一种避开条件就剔除。没有避开条件时 any([]) 为 False，所有菜都进入候选。
    candidates = [row for row in rows if not any(re.search(p, row["title"]) for p in avoid)]

    # 对剩余菜单算排序分。清淡和素食各贡献 0 或 1 分，只有住户有该偏好且菜名相符时才加分。
    # 例如，传入“香菜牛肉饭”和“清炒时蔬”两行，偏好只有 no_cilantro 时，进入排序的只剩“清炒时蔬”。
    def priority(row):
        name = row["title"]
        light = bool(re.search("清蒸|水煮蛋|清炒|清淡|时蔬|白灼|蔬菜", name))
        veg = bool(re.search("素|时蔬|蔬菜|青菜", name))
        return int("light" in preferences and light) + int("vegetarian" in preferences and veg)

    # 按分数降序排列，同分保留原来的相对顺序。sorted 返回新列表，原始查询结果仍可供其他步骤使用。
    labels = "、".join(CHOICES[k] for k in preferences)
    note = f"按你保存的“{labels}”参考菜名筛选，配料和做法请再向供餐人确认。"
    return sorted(candidates, key=priority, reverse=True), note
