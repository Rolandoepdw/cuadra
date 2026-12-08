"""Typed contracts for the pure v2 decision layer."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Mapping


class Mode(StrEnum):
    DISCOVERY = "DISCOVERY"
    RECOMMENDATION = "RECOMMENDATION"
    OBJECTION = "OBJECTION"
    CLOSING = "CLOSING"
    POST_SALE = "POST_SALE"
    HANDOFF = "HANDOFF"


class Move(StrEnum):
    RESPECT_REJECTION = "RESPECT_REJECTION"
    HANDOFF = "HANDOFF"
    ANSWER_QUESTION = "ANSWER_QUESTION"
    HANDLE_OBJECTION = "HANDLE_OBJECTION"
    ASK_DATA = "ASK_DATA"
    CONFIRM_SALE = "CONFIRM_SALE"
    PROPOSE_OFFER = "PROPOSE_OFFER"
    RECOMMEND_PRODUCT = "RECOMMEND_PRODUCT"
    DISCOVER_NEED = "DISCOVER_NEED"
    LIST_PRODUCTS = "LIST_PRODUCTS"
    SMALL_TALK = "SMALL_TALK"
    ASK_CLARIFY = "ASK_CLARIFY"
    HOLD = "HOLD"


class Intent(StrEnum):
    DISCOVER = "DISCOVER"
    PRICE = "PRICE"
    STOCK = "STOCK"
    SPEC = "SPEC"
    COMPARE = "COMPARE"
    BUY = "BUY"
    OBJECTION = "OBJECTION"
    REJECTION = "REJECTION"
    COMPLAINT = "COMPLAINT"
    SMALL_TALK = "SMALL_TALK"
    OTHER = "OTHER"


@dataclass(frozen=True)
class Understanding:
    intent: Intent = Intent.OTHER
    product_id: int | None = None
    product_query: str | None = None
    quantity: int | None = None
    missing_fields: tuple[str, ...] = ()
    objection: str | None = None
    is_question: bool = False
    needs_evidence: bool = False
    evidence: tuple[str, ...] = ()
    rejected: bool = False
    confirms: bool = False
    list_request: bool = False
    abusive: bool = False
    confidence: float = 0.0


@dataclass(frozen=True)
class TurnContext:
    mode: Mode = Mode.DISCOVERY
    stage: str = "OPEN"
    focus_product_id: int | None = None
    facts: Mapping[str, Any] = field(default_factory=dict)
    pending_offer: Mapping[str, Any] | None = None
    deal_id: int | None = None
    deal_status: str | None = None
    catalog_ready: bool = False


@dataclass(frozen=True)
class MoveChoice:
    move: Move
    reason: str
    evidence: tuple[str, ...] = ()
    needs_supplier: bool = False


@dataclass(frozen=True)
class Decision:
    mode_before: Mode
    mode_after: Mode
    move: Move
    reason: str
    evidence: tuple[str, ...] = ()
    needs_supplier: bool = False
