"""Agent business tools. Only Java can authorize residents and commit orders."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import tempfile
from datetime import date, datetime, time, timedelta
from functools import cache
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator


class ToolError(Exception):
    def __init__(self, status: int, code: str):
        self.status = status
        self.code = code
        super().__init__(code)


Id = Annotated[str, Field(min_length=1, max_length=128)]
Label = Annotated[str, Field(min_length=1, max_length=240)]
Count = Annotated[int, Field(ge=0)]
Quantity = Annotated[int, Field(ge=1, le=5)]
Slot = Literal["lunch", "dinner"]


class Card(BaseModel):
    # Serialize only declared, resident-facing scalar fields.
    model_config = ConfigDict(extra="ignore", strict=True)

    @field_validator("serviceDate", check_fields=False)
    @classmethod
    def calendar_date(cls, value):
        if value is not None:
            date.fromisoformat(value)
        return value

    @field_validator("cutoffAt", "expiresAt", check_fields=False)
    @classmethod
    def offset_datetime(cls, value):
        if datetime.fromisoformat(value).utcoffset() is None:
            raise ValueError("time offset required")
        return value


class Offer(Card):
    offerId: Id
    title: Label
    unitPriceFen: Count
    remainingQty: Count
    serviceDate: str
    slots: Annotated[list[Slot], Field(min_length=1, max_length=2)]
    cutoffAt: str


class Draft(Card):
    draftId: Id
    offerId: Id
    title: Label
    serviceDate: str
    slot: Slot
    qty: Quantity
    unitPriceFen: Count
    totalFen: Count
    pickupNote: Label
    cutoffAt: str
    expiresAt: str
    termsVersion: Count
    source: Literal["agent"]

    @model_validator(mode="after")
    def consistent_quote(self):
        if self.qty * self.unitPriceFen != self.totalFen:
            raise ValueError("inconsistent quote")
        if datetime.fromisoformat(self.expiresAt) > datetime.fromisoformat(self.cutoffAt):
            raise ValueError("invalid expiration")
        return self


class Order(Card):
    orderId: Id
    status: Literal["SUBMITTED", "CANCELLED", "COMPLETED"]
    totalFen: Count
    draftId: Id | None = None
    title: Label | None = None
    qty: Quantity | None = None
    serviceDate: str | None = None
    slot: Slot | None = None


def project(card, model):
    try:
        return model.model_validate(card).model_dump(exclude_none=True)
    except ValidationError:
        raise ToolError(502, "INVALID_TOOL_RESPONSE") from None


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
        if url.scheme == "http" and url.hostname not in ("localhost", "127.0.0.1", "::1"):
            raise ValueError("non-loopback Java service requires HTTPS")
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
        payload = self._call("GET", resource, params=params)
        entries = payload.get("items") if isinstance(payload, dict) else None
        if not isinstance(entries, list):
            raise ToolError(502, "INVALID_TOOL_RESPONSE")
        return [project(entry, model) for entry in entries]

    def offers(self):
        return self._list("offers", Offer)

    def my_orders(self, draft_id=None):
        if draft_id is not None:
            valid_id(draft_id)
        return self._list("my-orders", Order, {"draftId": draft_id} if draft_id else None)

    def create_draft(self, offer_id, slot, qty):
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

    def offers(self):
        return self._offers_at(self._clock().astimezone(_BEIJING))

    @staticmethod
    def _offers_at(now):
        cutoff = datetime.combine(now.date() + timedelta(days=1), time.min, _BEIJING)
        common = {
            "serviceDate": now.date().isoformat(), "cutoffAt": cutoff.isoformat(),
            "slots": ["dinner"], "remainingQty": 7,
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
                snapshot = {k: offer[k] for k in ("offerId","title","unitPriceFen","serviceDate","cutoffAt")}
                digest = hashlib.sha256(json.dumps([self._scope, self._key]).encode()).hexdigest()[:24]
                expires = min(datetime.fromisoformat(offer["cutoffAt"]), now + timedelta(minutes=10))
                draft = {
                    **snapshot, "draftId": "demo-" + digest, "slot": slot, "qty": qty,
                    "totalFen": qty * offer["unitPriceFen"], "source": "agent", "termsVersion": 1,
                    "pickupNote": "演示社区服务台，线下交接", "expiresAt": expires.isoformat(),
                }
                connection.execute("INSERT INTO demo_draft VALUES(?,?,?)",
                                   (self._scope, self._key, json.dumps(draft, ensure_ascii=False)))
                return draft
        finally:
            connection.close()
