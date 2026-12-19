"""Read the resident-visible post corpus via Java's scoped, paginated tool."""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator

from agenttools import JavaTools, Title, ToolError


SHANGHAI = ZoneInfo("Asia/Shanghai")


# 用 Pydantic 明确检索所需的字段。多余的返回字段会被忽略，避免整行原样传到下游。
class VisiblePost(BaseModel):
    """Only project fields used for retrieval and resident-facing evidence."""

    model_config = ConfigDict(extra="ignore", strict=True)
    postId: str
    title: Title
    body: Annotated[str, Field(max_length=1200)]
    category: Literal["idle", "meal", "sams"]
    state: Literal["open", "closed"]
    createdAt: str
    serviceDate: str | None = None
    cutoffAt: str | None = None

    # 帖子编号用于打开原帖。这里只接受标准形式的 UUID，不能用标题临时拼一个编号。
    @field_validator("postId")
    @classmethod
    def post_identifier(cls, value):
        if str(UUID(value)) != value.lower():
            raise ValueError("expected a canonical post UUID")
        return value

    # 发布时间是一个具体时刻，必须带时区。下方的供餐日只表示日历上的某天。
    @field_validator("createdAt", "cutoffAt")
    @classmethod
    def with_offset(cls, value):
        if value is not None and datetime.fromisoformat(value).utcoffset() is None:
            raise ValueError("expected a timestamp with a timezone offset")
        return value

    @field_validator("serviceDate")
    @classmethod
    def calendar_day(cls, value):
        if value is not None and date.fromisoformat(value).isoformat() != value:
            raise ValueError("expected an ISO calendar date")
        return value


def visible_posts(java_tools: JavaTools, *, history: bool = False, since: date | None = None) -> list[dict]:
    """Fetch all eligible pages. Never use a partial page set as evidence of absence.

    Java verifies the resident for each page. Its historical scope matches resident
    post detail visibility and may include closed posts. since is the inclusive
    Shanghai publication date, distinct from the advertised meal service date.
    """
    # 从工具接口构造分页参数。history 决定是否允许读到已结束的帖子，since 包含起始日。
    if type(history) is not bool or (since is not None and type(since) is not date):
        raise ToolError(422, "INVALID_POST_QUERY")
    query = {"mode": "history" if history else "current", "limit": 100}
    if since is not None:
        query["sinceDate"] = since.isoformat()
    # _list 会继续沿游标取页并逐条校验。limit=100 是单页上限，最终列表可能超过 100 条。
    posts = java_tools._list("posts", VisiblePost, query)
    for post in posts:
        # 这里再核对一次服务端过滤结果。按上海时间的发帖日判断，不用供餐日替代。
        if (not history and post["state"] != "open") or (
            since and datetime.fromisoformat(post["createdAt"]).astimezone(SHANGHAI).date() < since
        ):
            # 数据不符合请求条件时整次报错，避免混入不该出现的证据。
            raise ToolError(502, "INVALID_TOOL_RESPONSE")
    return posts
