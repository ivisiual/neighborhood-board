"""Agent business tools. Only Java can authorize residents and commit orders."""

# 阅读路线｜从工具名追到真实数据
# 想看“今晚有什么饭”，从 JavaTools.offers → _list → _call 顺着读，回来时看 project 如何生成卡片。
# 想看“帮我订两份”，读 create_draft。它只生成待确认的报价，正式提交订单由住户在小程序操作。
# 最后一段 DemoTools 提供同名演示方法，方便在没有 Java 服务时练习，不会写入真实订单。
# 在 ai-agent 目录执行 PYTHONPATH=src .venv/bin/python 进入交互环境，下面三行只访问临时演示数据。
# from agenttools import DemoTools
# demo = DemoTools("tutorial", "one")
# demo.create_draft("m01", "dinner", 2)["totalFen"]  # 得到 3600 分，也就是 36 元。
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import tempfile
from collections import Counter
from datetime import date, datetime, time, timedelta
from functools import cache
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

# httpx 负责和后端通信。Pydantic 把后端返回的普通字典校验成符合约定的卡片。
import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError, ValidationInfo, field_validator, model_validator


# 上层可根据 status 和 code 决定提示或重试，不需要从中文报错里猜发生了什么。
class ToolError(Exception):
    def __init__(self, status: int, code: str):
        self.status = status
        self.code = code
        super().__init__(code)


# Annotated 的第一项是 Python 类型，后面的 Field 加上校验条件。给重复使用的规则起名能避免各卡片标准不一。
Id = Annotated[str, Field(min_length=1, max_length=128)]
Title = Annotated[str, Field(min_length=1, max_length=100)]
PickupNote = Annotated[str, Field(min_length=1, max_length=240)]
# ge、le 分别是大于等于、小于等于。金额采用整数“分”，例如 1850 表示 18.50 元。
Count = Annotated[int, Field(ge=0, le=2**31 - 1)]
Amount = Annotated[int, Field(ge=0, le=2**63 - 1)]
Version = Annotated[int, Field(ge=1, le=2**63 - 1)]
# 这里检查 Java 编号的 UUID 文本格式。格式正确只是第一步，归属和权限仍由 Java 核验。
_UUID = re.compile(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}")

# 份数的上下限都包含在内。餐次只允许两个字符串，界面上的“午餐”“晚餐”要先转换成这些值。
Quantity = Annotated[int, Field(ge=1, le=5)]
Slot = Literal["lunch", "dinner"]


# 所有响应卡片的共同约束。extra="ignore" 会丢弃多余字段，strict=True 拒收类型不符的值。
class Card(BaseModel):
    # Serialize only declared, resident-facing scalar fields.
    model_config = ConfigDict(extra="ignore", strict=True)

    # 装饰器把下面的方法注册为字段校验器。字段在子类才定义，所以这里先关闭“字段是否已声明”的检查。
    @field_validator("offerId", "draftId", "orderId", check_fields=False)
    @classmethod
    def java_uuid(cls, value, info: ValidationInfo):
        # project 校验 Java 回包时会传 context。只有这条路径要求 UUID，演示编号 m01 另有校验方式。
        if info.context and info.context.get("java") and not _UUID.fullmatch(value):
            raise ValueError("Java resource IDs must be UUIDs")
        return value

    # 先按日历解析以排除不存在的日期，再转回字符串比对，确保保存的是统一的 YYYY-MM-DD 形式。
    @field_validator("serviceDate", check_fields=False)
    @classmethod
    def calendar_date(cls, value):
        if date.fromisoformat(value).isoformat() != value:
            raise ValueError("expected ISO calendar date")
        return value

    # 截单、过期、创建都是具体时刻。正则要求 Z 或时区偏移，fromisoformat 再查时间本身是否有效。
    @field_validator("cutoffAt", "expiresAt", "createdAt", check_fields=False)
    @classmethod
    def offset_datetime(cls, value):
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})", value):
            raise ValueError("expected timestamp with time offset")
        datetime.fromisoformat(value)
        return value


# 各种卡片共享的餐食快照。比如 termsVersion 表示这份餐食的条款版本，后面还有独立的订单版本。
class MealSnapshot(Card):
    offerId: Id
    title: Title
    unitPriceFen: Count
    serviceDate: str
    cutoffAt: str
    termsVersion: Version
    pickupNote: PickupNote


# 历史菜单故意只留展示信息。即使查到昨天的一道菜，住户也无法用这张卡片里的信息直接预订它。
class HistoricalMeal(Card):
    """Resident-facing menu record with no bookable identifier or pickup information."""
    title: Title
    serviceDate: str
    unitPriceFen: Count
    slots: Annotated[list[Slot], Field(min_length=1, max_length=2, json_schema_extra={"uniqueItems": True})]

    # uniqueItems 给接口文档展示约束。运行时再比较去重后的长度，防止出现两次 lunch。
    @field_validator("slots")
    @classmethod
    def distinct_slots(cls, slots):
        if len(set(slots)) != len(slots):
            raise ValueError("repeated meal slot")
        return slots


# 多继承把两组字段组合起来，再补 remainingQty。可订卡片因此同时拥有供餐编号、餐次和余量。
class Offer(MealSnapshot, HistoricalMeal):
    remainingQty: Count


# 热度只投影出菜名和排名。仅凭名次不能推断具体谁下了单，也不能判断这道菜现在还有没有货。
class PopularMeal(Card):
    title: Title
    rank: int = Field(ge=1, le=3)


# 预订快照多了“选中的一个餐次、几份、共多少钱”。草稿和正式订单共用这些字段。
class BookingSnapshot(MealSnapshot):
    draftId: Id
    slot: Slot
    qty: Quantity
    totalFen: Amount

    # mode="after" 表示等各字段通过校验后再比对它们之间的关系。例如 1800 分 × 2 必须等于 3600 分。
    @model_validator(mode="after")
    def consistent_quote(self):
        if self.qty * self.unitPriceFen != self.totalFen:
            raise ValueError("inconsistent quote")
        return self


# 草稿带有效期。它没有正式订单号，不能因为拿到了 draftId 就向用户说“已下单”。
class Draft(BookingSnapshot):
    expiresAt: str
    source: Literal["agent"]

    # 即使草稿自身有有效期，也不能允许它晚于商家的截单时间。两个时刻都带偏移量，可直接比较。
    @model_validator(mode="after")
    def valid_expiry(self):
        if datetime.fromisoformat(self.expiresAt) > datetime.fromisoformat(self.cutoffAt):
            raise ValueError("invalid expiration")
        return self


# 正式订单另有 orderId 和状态。source 表示最初来自手动操作还是助手，不能用它判断是否已完成。
class Order(BookingSnapshot):
    orderId: Id
    status: Literal["SUBMITTED", "CANCELLED", "COMPLETED"]
    source: Literal["manual", "agent"]
    createdAt: str
    version: Version


# project 在这里指“按指定模型挑出需要的字段”。传入的是卡片字典和类，例如 project(entry, Offer)。
def project(card, model):
    try:
        # 先校验并构建对象，再转回可序列化的字典。遇到不合约定的回包就报错，避免把错误数据交给聊天页。
        return model.model_validate(card, context={"java": True}).model_dump()
    except ValidationError:
        raise ToolError(502, "INVALID_TOOL_RESPONSE") from None


# Java 的资源 ID 和一般请求键格式不同。下面两个校验函数成功都直接结束，失败才抛异常。
def valid_java_id(value):
    if not isinstance(value, str) or not _UUID.fullmatch(value):
        raise ToolError(422, "INVALID_IDENTIFIER")


def valid_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", value):
        raise ToolError(422, "INVALID_IDENTIFIER")


# 一份订单草稿必须有菜品编号、合法餐次和 1 到 5 的整数份数。两套工具都会检查。
def validate_booking(offer_id, slot, qty):
    valid_id(offer_id)
    # Python 里 True 也能通过 isinstance(True, int)，这里要明确拒绝把布尔值当成“一份”。
    if slot not in ("lunch", "dinner") or type(qty) is not int or not 1 <= qty <= 5:
        raise ToolError(422, "INVALID_DRAFT_ARGUMENTS")


# 真实工具实例只服务一次受委托的请求。要新增业务查询，可先对照 offers 如何组织参数和校验返回。
class JavaTools:
    """One trusted turn. Credentials are supplied by the host and never by the model."""

    def __init__(self, base_url, service_token, delegation_token, request_key, *, transport=None):
        # 只接收固定的服务入口。拆开地址检查，路径由后面的工具代码决定，避免把身份凭证发到任意网址。
        url = urlsplit(base_url)
        if (url.scheme not in ("https", "http") or not url.hostname or url.username
                or url.password or url.query or url.fragment or url.path not in ("", "/")):
            raise ValueError("JAVA_BASE_URL must be a fixed service origin")
        # 本机回环和显式开启的 Compose 演示地址允许 HTTP，其他地址要求 HTTPS。
        compose_demo = os.getenv("AGENT_COMPOSE_HTTP") == "1" and url.netloc == "backend:8080"
        if url.scheme == "http" and url.hostname not in ("localhost", "127.0.0.1", "::1") and not compose_demo:
            raise ValueError("Java requires HTTPS outside loopback or the explicitly enabled demo service")
        # 检查两种凭证都非空且不含空格、换行等字符。这里只检查形式，真正的身份校验在服务端。
        for token in (service_token, delegation_token):
            if not token or not re.fullmatch(r"[!-~]+", token):
                raise ValueError("missing or invalid service credential")
        valid_id(request_key)
        self._base = base_url.rstrip("/") + "/internal/tools/"
        # Authorization 标识哪个服务在调用，X-Delegation-Token 限定本轮代表哪位住户、能做什么。
        self._auth = {
            "Authorization": "Bearer " + service_token,
            "X-Delegation-Token": delegation_token,
        }
        self._request_key = request_key
        self._transport = transport

    # 所有 Java 工具共用的 HTTP 请求步骤。params 放查询条件，body 放需要提交的 JSON 内容。
    def _call(self, method, resource, *, params=None, body=None):
        # 复制请求头后再改，防止下一次 GET 带上上一次 POST 的键。同一写请求重试沿用同一个幂等键。
        headers = dict(self._auth)
        if method == "POST":
            headers["Idempotency-Key"] = self._request_key
        try:
            # 禁止自动跟随重定向，也不从环境读取代理。测试可传入 transport 替代真实网络。
            with httpx.Client(timeout=3.0, follow_redirects=False, trust_env=False,
                              transport=self._transport) as client:
                # 这里的 stream 是分块读取后端回包。收齐后才解析 JSON，每个块追加前检查总量不超过 512 KiB。
                with client.stream(method, self._base + resource, headers=headers,
                                   params=params, json=body) as response:
                    status = response.status_code
                    data = bytearray()
                    for chunk in response.iter_bytes():
                        if len(data) + len(chunk) > 512 * 1024:
                            raise ToolError(502, "INVALID_TOOL_RESPONSE")
                        data.extend(chunk)
        # 超时和其他 HTTP 通信故障分别映射到 504 和 503。上层据此区分“等太久”和“服务不可达”。
        except httpx.TimeoutException:
            raise ToolError(504, "TOOL_TIMEOUT") from None
        except httpx.HTTPError:
            raise ToolError(503, "TOOL_UNAVAILABLE") from None
        try:
            # 即使 HTTP 报错也尝试解析 JSON，以便安全地提取业务错误码。解析失败先记为 None。
            payload = json.loads(data)
        except (ValueError, UnicodeDecodeError):
            payload = None
        # 非成功响应只转交格式合规的错误码。若上游返回 HTML 或内部堆栈，住户不会直接看到它们。
        if not 200 <= status < 300:
            # No upstream exception messages or response bodies reach the model/client.
            code = payload.get("code") if isinstance(payload, dict) else None
            if not isinstance(code, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", code):
                code = "TOOL_REJECTED"
            raise ToolError(status if 400 <= status <= 599 else 502, code)
        # HTTP 成功但没有有效 JSON 同样不能继续。空列表 [] 仍是合法 JSON，与 None 有区别。
        if payload is None:
            raise ToolError(502, "INVALID_TOOL_RESPONSE")
        return payload

    # 用游标连续读页。rows 累积已校验的记录，cursors 记住走过的游标，query 是本次调用独立的查询参数。
    def _list(self, resource, model, params=None):
        query = dict(params or {})
        rows, cursors = [], set()
        # 每页最多 100 条，最多取 10 页。缺少 nextCursor 属于协议错误。它显式为 null 才表示最后一页。
        for _ in range(10):
            payload = self._call("GET", resource, params=query)
            if not isinstance(payload, dict) or "nextCursor" not in payload:
                raise ToolError(502, "INVALID_TOOL_RESPONSE")
            page = payload.get("items")
            if not isinstance(page, list) or len(page) > 100:
                raise ToolError(502, "INVALID_TOOL_RESPONSE")
            # 每条都走 project。某一条校验失败就中止，避免混着错误卡片一起返回。
            rows.extend(project(entry, model) for entry in page)
            cursor = payload["nextCursor"]
            # 按 draftId 回查允许零条或同一草稿的一条订单，不应出现分页、其他草稿或多笔结果。
            if "draftId" in query and (cursor is not None or len(rows) > 1 or
                                       any(row["draftId"] != query["draftId"] for row in rows)):
                raise ToolError(502, "INVALID_TOOL_RESPONSE")
            if cursor is None:
                return rows
            # 游标只能原样传回，不能自己加一。重复游标意味着有可能永远读同一页。
            if not isinstance(cursor, str) or not 1 <= len(cursor) <= 1024 or cursor in cursors:
                raise ToolError(502, "INVALID_TOOL_RESPONSE")
            cursors.add(cursor)
            query["cursor"] = cursor
        # 读完上限仍有下一页就报告限制，避免把部分结果误说成全部。
        # 如果第十页的 nextCursor 为 null 时已在上面返回。第十页还给出新游标才会走到这里。
        raise ToolError(503, "TOOL_RESULT_LIMIT")

    # 帖子的分页与可见性检查在 post_source 中。把 self 传过去可以复用本轮凭证和 _call。
    def visible_posts(self, *, history=False, since=None):
        from post_source import visible_posts
        return visible_posts(self, history=history, since=since)

    # 例如，查指定日期的晚餐就传 day 和 slot="dinner"。没提供的筛选项不放进查询参数。
    def offers(self, *, day=None, slot=None):
        params = {"limit": 100}
        if day:
            params["serviceDate"] = day
        if slot:
            params["slot"] = slot
        return self._list("offers", Offer, params)

    # 历史菜单单独用只读模型。即使后端意外返回了别的日期也不能拿来回答“昨天吃什么”。
    def menu_history(self, day):
        rows = self._list("menu-history", HistoricalMeal, {"serviceDate": day, "limit": 100})
        if any(row["serviceDate"] != day for row in rows):
            raise ToolError(502, "INVALID_TOOL_RESPONSE")
        return rows

    # 查询起止日期内的聚合排名，最多三道菜，一次返回。这里的参数是 date 对象，要先转成日期字符串。
    def meal_popularity(self, start: date, end: date, slot=None):
        params = {"fromDate": start.isoformat(), "toDate": end.isoformat()}
        if slot:
            params["slot"] = slot
        result = self._call("GET", "meal-popularity", params=params)
        # get 的默认值 False 用于识别缺失字段。约定只接受明确的 nextCursor=null。
        if (not isinstance(result, dict) or result.get("nextCursor", False) is not None
                or not isinstance(result.get("items"), list) or len(result["items"]) > 3):
            raise ToolError(502, "INVALID_TOOL_RESPONSE")
        rows = [project(item, PopularMeal) for item in result["items"]]
        # 从 0 开始检查。第一名必须是 1，之后允许同名次或递增一位，例如 1、1、2 合法。菜名不能重复。
        last, seen = 0, set()
        for row in rows:
            title = row["title"].strip()
            if not title or title in seen or row["rank"] not in (last, last + 1):
                raise ToolError(502, "INVALID_TOOL_RESPONSE")
            seen.add(title)
            last = row["rank"]
        return rows

    # “我的”由本轮委托决定。传了草稿号可用于确认回包丢失后的查询，无须再次发送写请求。
    def my_orders(self, draft_id=None):
        if draft_id is not None:
            valid_java_id(draft_id)
        return self._list("my-orders", Order, {"draftId": draft_id} if draft_id else None)

    # 调用前检查用户选的三个值，调用后再核对回包是否仍是同一道菜、同一餐次和份数。
    def create_draft(self, offer_id, slot, qty):
        valid_java_id(offer_id)
        validate_booking(offer_id, slot, qty)
        # 请求只提交选择，价格、可用性和过期时间由 Java 返回。模型无法通过这份请求改价。
        fields = {"offerId": offer_id, "slot": slot, "qty": qty}
        result = project(self._call("POST", "order-drafts", body=fields), Draft)
        if any(result[key] != value for key, value in fields.items()):
            raise ToolError(502, "INVALID_TOOL_RESPONSE")
        return result


# 以下是离线演示实现。统一使用上海时区决定哪天供餐，避免系统时区不同让演示跨天。
_BEIJING = ZoneInfo("Asia/Shanghai")


# @cache 让默认临时目录在当前进程中复用，便于下次创建工具对象时查到刚才的演示草稿。
@cache
def _demo_dir():
    return tempfile.TemporaryDirectory(prefix="linliji-demo-tools-")


class DemoTools:
    """Synthetic offers, isolated per-resident draft replay and no order mutation."""

    # scope 隔离不同演示身份，request_key 标记同一次操作。可注入测试数据库和固定时钟来复现过期边界。
    def __init__(self, scope: str, request_key: str, *, db_path=None, clock=None):
        if not isinstance(scope, str) or not scope:
            raise ValueError("expected a trusted demo scope")
        valid_id(request_key)
        self._scope = scope
        self._key = request_key
        self._db = db_path or (Path(_demo_dir().name) / "drafts.sqlite")
        self._clock = clock or (lambda: datetime.now(_BEIJING))

    # 演示环境无法查询住户帖子，报告数据源不可用。历史菜单方法则用空列表表示没有演示记录。
    def visible_posts(self, *, history=False, since=None):
        # This demo contains synthetic meal offers, with no resident post corpus.
        raise ToolError(503, "POSTS_SOURCE_UNAVAILABLE")

    def menu_history(self, day):
        # The offline demo has no historical menu archive.
        return []

    # 热度用可重复的模拟数字生成。Counter 按菜名累加，午晚餐都有的同名菜会归到一起。
    def meal_popularity(self, start, end, slot=None):
        # Synthetic booking totals for a rolling month, isolated from every resident data source.
        today = self._clock().astimezone(_BEIJING).date()
        counts = Counter()
        # offset=0 代表今天。range 的右端不包含在内，所以起始日期换算后加 1，再限制到最近 30 天。
        for offset in range(max(0, (today - end).days), min(30, (today - start).days + 1)):
            day = today.toordinal() - offset
            if slot != "lunch":
                counts.update({"番茄牛腩饭": 8 + day % 5, "时蔬饭": 4 + day % 3})
            if slot != "dinner":
                counts.update({"少油轻食便当": 6 + day % 4, "时蔬饭": 2 + day % 4})
        # 对不同总数降序排序，名次取所在位置加一，相同总数并列。最后只返回前三道的名称与排名。
        ranks = sorted(set(counts.values()), reverse=True)
        return [{"title": title, "rank": ranks.index(total) + 1} for title, total in counts.most_common(3)]

    # 先按当前日期造演示菜单，再同时应用日期和餐次筛选。任一条件为空就不限制对应维度。
    def offers(self, *, day=None, slot=None):
        rows = self._offers_at(self._clock().astimezone(_BEIJING))
        return [row for row in rows if (not day or row["serviceDate"] == day)
                and (not slot or slot in row["slots"])]

    # 静态方法只依赖传入时间。把次日零点当作演示截单时间，**common 展开各菜共同使用的字段。
    @staticmethod
    def _offers_at(now):
        cutoff = datetime.combine(now.date() + timedelta(days=1), time.min, _BEIJING)
        common = {
            "serviceDate": now.date().isoformat(), "cutoffAt": cutoff.isoformat(),
            "slots": ["dinner"], "remainingQty": 7, "termsVersion": 1,
            "pickupNote": "演示社区服务台，线下交接",
        }
        return [
            {**common, "offerId": "m01", "title": "番茄牛腩饭", "unitPriceFen": 1800},
            {**common, "offerId": "m02", "title": "时蔬饭", "unitPriceFen": 1200},
        ]

    # 即便刚刚生成了草稿，演示订单列表仍是空的。这个场景可用来检查前端能否分清两种状态。
    def my_orders(self, draft_id=None):
        if draft_id is not None:
            valid_id(draft_id)
        # This isolated fixture starts without confirmed orders, including after creating a draft.
        return []

    # 演示幂等流程可以连续调用两次来理解。相同住户、请求键和选择应拿到同一张未过期报价。
    def create_draft(self, offer_id, slot, qty):
        validate_booking(offer_id, slot, qty)
        connection = sqlite3.connect(self._db, timeout=3.0)
        try:
            # with connection 管理提交和回滚。BEGIN IMMEDIATE 先申请写事务，避免两个请求同时判断“还没有草稿”。
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                # scope 与 request_key 一起组成主键，因此不同演示范围即便用了相同请求键也不会读到彼此的报价。
                connection.execute(
                    "CREATE TABLE IF NOT EXISTS demo_draft (scope TEXT, request_key TEXT, "
                    "quote TEXT NOT NULL, PRIMARY KEY(scope,request_key))"
                )
                # 问号是 SQL 参数占位符，值由驱动绑定。fetchone 没找到返回 None，找到则 row[0] 为报价 JSON。
                row = connection.execute(
                    "SELECT quote FROM demo_draft WHERE scope=? AND request_key=?",
                    (self._scope, self._key),
                ).fetchone()
                now = self._clock().astimezone(_BEIJING)
                # 找到旧报价后先查参数是否冲突，再查是否过期。两项都通过就返回原报价。
                if row:
                    draft = json.loads(row[0])
                    if (draft["offerId"], draft["slot"], draft["qty"]) != (offer_id, slot, qty):
                        raise ToolError(409, "IDEMPOTENCY_CONFLICT")
                    if now >= datetime.fromisoformat(draft["expiresAt"]):
                        raise ToolError(410, "DRAFT_EXPIRED")
                    return draft
                # 首次请求才重新找菜。next 的第二个参数是找不到时的默认值，接下来分别检查餐次和余量。
                offer = next((item for item in self._offers_at(now) if item["offerId"] == offer_id), None)
                if offer is None or slot not in offer["slots"]:
                    raise ToolError(404, "OFFER_NOT_FOUND")
                if qty > offer["remainingQty"]:
                    raise ToolError(409, "OUT_OF_STOCK")
                # 只复制快照定义的字段。用演示身份和请求键派生可重复的草稿号，便于识别同一次请求。
                snapshot = {k: offer[k] for k in MealSnapshot.model_fields}
                digest = hashlib.sha256(json.dumps([self._scope, self._key]).encode()).hexdigest()[:24]
                # 报价最多保留十分钟。比如还剩三分钟截单，取较早时刻，因此这次只有三分钟有效。
                expires = min(datetime.fromisoformat(offer["cutoffAt"]), now + timedelta(minutes=10))
                draft = {
                    **snapshot, "draftId": "demo-" + digest, "slot": slot, "qty": qty,
                    "totalFen": qty * offer["unitPriceFen"], "source": "agent", "expiresAt": expires.isoformat(),
                }
                # 先把整张报价序列化保存，再返回。重试会读回当时的快照，不会按重试时间延长有效期。
                connection.execute("INSERT INTO demo_draft VALUES(?,?,?)",
                                   (self._scope, self._key, json.dumps(draft, ensure_ascii=False)))
                return draft
        # 事务上下文不会替我们关闭连接。finally 确保提前返回或遇到异常也能释放文件和数据库资源。
        finally:
            connection.close()
