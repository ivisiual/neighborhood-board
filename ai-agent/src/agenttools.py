"""Agent business tools. Only Java can authorize residents and commit orders."""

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

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError, ValidationInfo, field_validator, model_validator


class ToolError(Exception):
    def __init__(self, status: int, code: str):
        self.status = status
        self.code = code
        super().__init__(code)


Id = Annotated[str, Field(min_length=1, max_length=128)]
Title = Annotated[str, Field(min_length=1, max_length=100)]
PickupNote = Annotated[str, Field(min_length=1, max_length=240)]
Count = Annotated[int, Field(ge=0, le=2**31 - 1)]
Amount = Annotated[int, Field(ge=0, le=2**63 - 1)]
Version = Annotated[int, Field(ge=1, le=2**63 - 1)]
_UUID = re.compile(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}")

Quantity = Annotated[int, Field(ge=1, le=5)]
Slot = Literal["lunch", "dinner"]


class Card(BaseModel):
    # Serialize only declared, resident-facing scalar fields.
    model_config = ConfigDict(extra="ignore", strict=True)

    @field_validator("offerId", "draftId", "orderId", check_fields=False)
    @classmethod
    def java_uuid(cls, value, info: ValidationInfo):
        if info.context and info.context.get("java") and not _UUID.fullmatch(value):
            raise ValueError("Java resource IDs must be UUIDs")
        return value

    @field_validator("serviceDate", check_fields=False)
    @classmethod
    def calendar_date(cls, value):
        if date.fromisoformat(value).isoformat() != value:
            raise ValueError("expected ISO calendar date")
        return value

    @field_validator("cutoffAt", "expiresAt", "createdAt", check_fields=False)
    @classmethod
    def offset_datetime(cls, value):
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})", value):
            raise ValueError("expected timestamp with time offset")
        datetime.fromisoformat(value)
        return value


class MealSnapshot(Card):
    offerId: Id
    title: Title
    unitPriceFen: Count
    serviceDate: str
    cutoffAt: str
    termsVersion: Version
    pickupNote: PickupNote


class HistoricalMeal(Card):
    """Resident-facing menu record with no bookable identifier or pickup information."""
    title: Title
    serviceDate: str
    unitPriceFen: Count
    slots: Annotated[list[Slot], Field(min_length=1, max_length=2, json_schema_extra={"uniqueItems": True})]

    @field_validator("slots")
    @classmethod
    def distinct_slots(cls, slots):
        if len(set(slots)) != len(slots):
            raise ValueError("repeated meal slot")
        return slots


class Offer(MealSnapshot, HistoricalMeal):
    remainingQty: Count


class PopularMeal(Card):
    title: Title
    rank: int = Field(ge=1, le=3)


class BookingSnapshot(MealSnapshot):
    draftId: Id
    slot: Slot
    qty: Quantity
    totalFen: Amount

    @model_validator(mode="after")
    def consistent_quote(self):
        if self.qty * self.unitPriceFen != self.totalFen:
            raise ValueError("inconsistent quote")
        return self


class Draft(BookingSnapshot):
    expiresAt: str
    source: Literal["agent"]

    @model_validator(mode="after")
    def valid_expiry(self):
        if datetime.fromisoformat(self.expiresAt) > datetime.fromisoformat(self.cutoffAt):
            raise ValueError("invalid expiration")
        return self


class Order(BookingSnapshot):
    orderId: Id
    status: Literal["SUBMITTED", "CANCELLED", "COMPLETED"]
    source: Literal["manual", "agent"]
    createdAt: str
    version: Version


def project(card, model):
    try:
        return model.model_validate(card, context={"java": True}).model_dump()
    except ValidationError:
        raise ToolError(502, "INVALID_TOOL_RESPONSE") from None


def valid_java_id(value):
    if not isinstance(value, str) or not _UUID.fullmatch(value):
        raise ToolError(422, "INVALID_IDENTIFIER")


def valid_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", value):
        raise ToolError(422, "INVALID_IDENTIFIER")


def validate_booking(offer_id, slot, qty):
    valid_id(offer_id)
    if slot not in ("lunch", "dinner") or type(qty) is not int or not 1 <= qty <= 5:
        raise ToolError(422, "INVALID_DRAFT_ARGUMENTS")


class JavaTools:
    """One trusted turn. Credentials are supplied by the host and never by the model."""

    def __init__(self, base_url, service_token, delegation_token, request_key, *, transport=None):
        url = urlsplit(base_url)
        if (url.scheme not in ("https", "http") or not url.hostname or url.username
                or url.password or url.query or url.fragment or url.path not in ("", "/")):
            raise ValueError("JAVA_BASE_URL must be a fixed service origin")
        compose_demo = os.getenv("AGENT_COMPOSE_HTTP") == "1" and url.netloc == "backend:8080"
        if url.scheme == "http" and url.hostname not in ("localhost", "127.0.0.1", "::1") and not compose_demo:
            raise ValueError("Java requires HTTPS outside loopback or the explicitly enabled demo service")
        for token in (service_token, delegation_token):
            if not token or not re.fullmatch(r"[!-~]+", token):
                raise ValueError("missing or invalid service credential")
        valid_id(request_key)
        self._base = base_url.rstrip("/") + "/internal/tools/"
        self._auth = {
            "Authorization": "Bearer " + service_token,
            "X-Delegation-Token": delegation_token,
        }
        self._request_key = request_key
        self._transport = transport

    def _call(self, method, resource, *, params=None, body=None):
        headers = dict(self._auth)
        if method == "POST":
            headers["Idempotency-Key"] = self._request_key
        try:
            with httpx.Client(timeout=3.0, follow_redirects=False, trust_env=False,
                              transport=self._transport) as client:
                with client.stream(method, self._base + resource, headers=headers,
                                   params=params, json=body) as response:
                    status = response.status_code
                    data = bytearray()
                    for chunk in response.iter_bytes():
                        if len(data) + len(chunk) > 512 * 1024:
                            raise ToolError(502, "INVALID_TOOL_RESPONSE")
                        data.extend(chunk)
        except httpx.TimeoutException:
            raise ToolError(504, "TOOL_TIMEOUT") from None
        except httpx.HTTPError:
            raise ToolError(503, "TOOL_UNAVAILABLE") from None
        try:
            payload = json.loads(data)
        except (ValueError, UnicodeDecodeError):
            payload = None
        if not 200 <= status < 300:
            # No upstream exception messages or response bodies reach the model/client.
            code = payload.get("code") if isinstance(payload, dict) else None
            if not isinstance(code, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", code):
                code = "TOOL_REJECTED"
            raise ToolError(status if 400 <= status <= 599 else 502, code)
        if payload is None:
            raise ToolError(502, "INVALID_TOOL_RESPONSE")
        return payload

    def _list(self, resource, model, params=None):
        query = dict(params or {})
        rows, cursors = [], set()
        for _ in range(10):
            payload = self._call("GET", resource, params=query)
            if not isinstance(payload, dict) or "nextCursor" not in payload:
                raise ToolError(502, "INVALID_TOOL_RESPONSE")
            page = payload.get("items")
            if not isinstance(page, list) or len(page) > 100:
                raise ToolError(502, "INVALID_TOOL_RESPONSE")
            rows.extend(project(entry, model) for entry in page)
            cursor = payload["nextCursor"]
            if "draftId" in query and (cursor is not None or len(rows) > 1 or
                                       any(row["draftId"] != query["draftId"] for row in rows)):
                raise ToolError(502, "INVALID_TOOL_RESPONSE")
            if cursor is None:
                return rows
            if not isinstance(cursor, str) or not 1 <= len(cursor) <= 1024 or cursor in cursors:
                raise ToolError(502, "INVALID_TOOL_RESPONSE")
            cursors.add(cursor)
            query["cursor"] = cursor
        raise ToolError(503, "TOOL_RESULT_LIMIT")

    def visible_posts(self, *, history=False, since=None):
        from post_source import visible_posts
        return visible_posts(self, history=history, since=since)

    def offers(self, *, day=None, slot=None):
        params = {"limit": 100}
        if day:
            params["serviceDate"] = day
        if slot:
            params["slot"] = slot
        return self._list("offers", Offer, params)

    def menu_history(self, day):
        rows = self._list("menu-history", HistoricalMeal, {"serviceDate": day, "limit": 100})
        if any(row["serviceDate"] != day for row in rows):
            raise ToolError(502, "INVALID_TOOL_RESPONSE")
        return rows

    def meal_popularity(self, start: date, end: date, slot=None):
        params = {"fromDate": start.isoformat(), "toDate": end.isoformat()}
        if slot:
            params["slot"] = slot
        result = self._call("GET", "meal-popularity", params=params)
        if (not isinstance(result, dict) or result.get("nextCursor", False) is not None
                or not isinstance(result.get("items"), list) or len(result["items"]) > 3):
            raise ToolError(502, "INVALID_TOOL_RESPONSE")
        rows = [project(item, PopularMeal) for item in result["items"]]
        last, seen = 0, set()
        for row in rows:
            title = row["title"].strip()
            if not title or title in seen or row["rank"] not in (last, last + 1):
                raise ToolError(502, "INVALID_TOOL_RESPONSE")
            seen.add(title)
            last = row["rank"]
        return rows

    def my_orders(self, draft_id=None):
        if draft_id is not None:
            valid_java_id(draft_id)
        return self._list("my-orders", Order, {"draftId": draft_id} if draft_id else None)

    def create_draft(self, offer_id, slot, qty):
        valid_java_id(offer_id)
        validate_booking(offer_id, slot, qty)
        fields = {"offerId": offer_id, "slot": slot, "qty": qty}
        result = project(self._call("POST", "order-drafts", body=fields), Draft)
        if any(result[key] != value for key, value in fields.items()):
            raise ToolError(502, "INVALID_TOOL_RESPONSE")
        return result


_BEIJING = ZoneInfo("Asia/Shanghai")


@cache
def _demo_dir():
    return tempfile.TemporaryDirectory(prefix="linliji-demo-tools-")


class DemoTools:
    """Synthetic offers, isolated per-resident draft replay and no order mutation."""

    def __init__(self, scope: str, request_key: str, *, db_path=None, clock=None):
        if not isinstance(scope, str) or not scope:
            raise ValueError("expected a trusted demo scope")
        valid_id(request_key)
        self._scope = scope
        self._key = request_key
        self._db = db_path or (Path(_demo_dir().name) / "drafts.sqlite")
        self._clock = clock or (lambda: datetime.now(_BEIJING))

    def visible_posts(self, *, history=False, since=None):
        # This demo contains synthetic meal offers, with no resident post corpus.
        raise ToolError(503, "POSTS_SOURCE_UNAVAILABLE")

    def menu_history(self, day):
        # The offline demo has no historical menu archive.
        return []

    def meal_popularity(self, start, end, slot=None):
        # Synthetic booking totals for a rolling month, isolated from every resident data source.
        today = self._clock().astimezone(_BEIJING).date()
        counts = Counter()
        for offset in range(max(0, (today - end).days), min(30, (today - start).days + 1)):
            day = today.toordinal() - offset
            if slot != "lunch":
                counts.update({"番茄牛腩饭": 8 + day % 5, "时蔬饭": 4 + day % 3})
            if slot != "dinner":
                counts.update({"少油轻食便当": 6 + day % 4, "时蔬饭": 2 + day % 4})
        ranks = sorted(set(counts.values()), reverse=True)
        return [{"title": title, "rank": ranks.index(total) + 1} for title, total in counts.most_common(3)]

    def offers(self, *, day=None, slot=None):
        rows = self._offers_at(self._clock().astimezone(_BEIJING))
        return [row for row in rows if (not day or row["serviceDate"] == day)
                and (not slot or slot in row["slots"])]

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

    def my_orders(self, draft_id=None):
        if draft_id is not None:
            valid_id(draft_id)
        # This isolated fixture starts without confirmed orders, including after creating a draft.
        return []

    def create_draft(self, offer_id, slot, qty):
        validate_booking(offer_id, slot, qty)
        connection = sqlite3.connect(self._db, timeout=3.0)
        try:
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                connection.execute(
                    "CREATE TABLE IF NOT EXISTS demo_draft (scope TEXT, request_key TEXT, "
                    "quote TEXT NOT NULL, PRIMARY KEY(scope,request_key))"
                )
                row = connection.execute(
                    "SELECT quote FROM demo_draft WHERE scope=? AND request_key=?",
                    (self._scope, self._key),
                ).fetchone()
                now = self._clock().astimezone(_BEIJING)
                if row:
                    draft = json.loads(row[0])
                    if (draft["offerId"], draft["slot"], draft["qty"]) != (offer_id, slot, qty):
                        raise ToolError(409, "IDEMPOTENCY_CONFLICT")
                    if now >= datetime.fromisoformat(draft["expiresAt"]):
                        raise ToolError(410, "DRAFT_EXPIRED")
                    return draft
                offer = next((item for item in self._offers_at(now) if item["offerId"] == offer_id), None)
                if offer is None or slot not in offer["slots"]:
                    raise ToolError(404, "OFFER_NOT_FOUND")
                if qty > offer["remainingQty"]:
                    raise ToolError(409, "OUT_OF_STOCK")
                snapshot = {k: offer[k] for k in MealSnapshot.model_fields}
                digest = hashlib.sha256(json.dumps([self._scope, self._key]).encode()).hexdigest()[:24]
                expires = min(datetime.fromisoformat(offer["cutoffAt"]), now + timedelta(minutes=10))
                draft = {
                    **snapshot, "draftId": "demo-" + digest, "slot": slot, "qty": qty,
                    "totalFen": qty * offer["unitPriceFen"], "source": "agent", "expiresAt": expires.isoformat(),
                }
                connection.execute("INSERT INTO demo_draft VALUES(?,?,?)",
                                   (self._scope, self._key, json.dumps(draft, ensure_ascii=False)))
                return draft
        finally:
            connection.close()
