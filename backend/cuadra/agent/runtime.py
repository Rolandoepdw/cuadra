"""Minimum v2 turn runtime.

It wires the ledger, pure policy, tool reads, composition and outbox. The LLM
and tool adapters are injected so this unit stays testable and has no hidden
fallback: a failed composer fails the turn before a message is queued.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Awaitable, Callable, Mapping

from cuadra.ai import memory
from cuadra.agent import actions, events, outbox, policy, state
from cuadra.agent.contracts import (
    Decision,
    Mode,
    Move,
    TurnContext,
    Understanding,
)
from cuadra.domain import catalog, conversations
from cuadra.domain.errors import Invalid


@dataclass(frozen=True)
class TurnInput:
    conversation_id: int
    text: str
    turn_key: str
    channel: str
    account_id: str | None = None
    thread_id: str | None = None


@dataclass(frozen=True)
class ToolSnapshot:
    evidence: tuple[str, ...] = ()
    data: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TurnResult:
    conversation_id: int
    reply: str
    decision: Decision | None
    state: dict
    outbox_id: int
    duplicate: bool = False
    escalation_id: int | None = None
    sale_id: int | None = None
    order_code: str | None = None
    sale_status: str | None = None
    sale_error: str | None = None
    tools: ToolSnapshot = field(default_factory=ToolSnapshot)


UnderstandFn = Callable[[TurnContext, str], Awaitable[Understanding]]
ToolsFn = Callable[[TurnContext, Understanding], Awaitable[ToolSnapshot]]
ComposeFn = Callable[
    [TurnContext, Understanding, Decision, ToolSnapshot], Awaitable[str]
]


def _projected_context(conn, conversation_id: int) -> TurnContext:
    projected = state.get_state(conn, conversation_id)
    if projected is None:
        rows = events.list_events(conn, conversation_id)
        projected = (
            state.fold(rows, conversation_id=conversation_id)
            if rows
            else state.empty_state(conversation_id)
        )
    try:
        mode = Mode(projected.get("mode") or Mode.DISCOVERY)
    except ValueError:
        mode = Mode.DISCOVERY
    return TurnContext(
        mode=mode,
        stage=projected.get("stage") or "OPEN",
        focus_product_id=projected.get("focus_product_id"),
        facts=projected.get("facts") or {},
        pending_offer=projected.get("pending_offer"),
        deal_id=projected.get("deal_id"),
        deal_status=projected.get("deal_status"),
    )


async def handle_turn(
    conn,
    turn: TurnInput,
    *,
    understand: UnderstandFn,
    run_tools: ToolsFn,
    compose: ComposeFn,
) -> TurnResult:
    """Run one real turn and persist its ledger, state and outbox row."""
    conversation = conversations.get_conversation(conn, turn.conversation_id)
    outbox_key = f"{turn.turn_key}:outbox"
    existing = outbox.get_by_key(conn, outbox_key)
    if existing is not None:
        projected = state.get_state(conn, turn.conversation_id)
        if projected is None:
            projected = state.project(conn, turn.conversation_id)
        return TurnResult(
            conversation_id=turn.conversation_id,
            reply=str((existing.get("payload") or {}).get("text") or ""),
            decision=None,
            state=projected,
            outbox_id=int(existing["id"]),
            duplicate=True,
        )

    context = _projected_context(conn, turn.conversation_id)
    events.append_event(
        conn,
        turn.conversation_id,
        "message_inbound",
        {"text": turn.text},
        actor="customer",
        idempotency_key=f"{turn.turn_key}:in",
    )
    understanding = await understand(context, turn.text)
    tools = await run_tools(context, understanding)
    focus_product_id = tools.data.get("focus_product_id")
    product = None
    if focus_product_id is not None:
        context = replace(context, focus_product_id=int(focus_product_id))
        try:
            product = catalog.get_product(conn, int(focus_product_id))
        except catalog.NotFound:
            product = None
    if tools.evidence:
        understanding = replace(understanding, evidence=tuple(tools.evidence))
        context = replace(context, catalog_ready=True)

    # Deterministic facts keep the sale data even when the model is unavailable.
    memory.capture_facts(conn, conversation, turn.text, product=product)
    facts = memory.facts_map(conn, turn.conversation_id)
    if facts != dict(context.facts):
        events.append_event(
            conn,
            turn.conversation_id,
            "facts_updated",
            {"facts": facts},
            actor="system",
            idempotency_key=f"{turn.turn_key}:facts",
        )
        context = replace(context, facts=facts)

    if context.pending_offer is not None:
        slots = actions.sale_slots(conn, conversation, facts)
        understanding = replace(
            understanding,
            missing_fields=tuple(actions.missing_sale_fields(slots)),
        )

    decision = policy.decide(context, understanding)

    escalation_id = None
    sale = None
    sale_error = None
    if (
        decision.move in (Move.PROPOSE_OFFER, Move.RECOMMEND_PRODUCT)
        and context.focus_product_id is not None
    ):
        if product is None:
            try:
                product = catalog.get_product(conn, int(context.focus_product_id))
            except catalog.NotFound:
                product = None
        if product is not None:
            quantity = int(
                understanding.quantity
                or (context.pending_offer or {}).get("quantity")
                or 1
            )
            offer, deal = actions.open_offer(
                conn,
                conversation,
                product,
                quantity=quantity,
                turn_key=turn.turn_key,
            )
            context = replace(
                context, pending_offer=offer, deal_id=int(deal["id"])
            )

    if (
        decision.move == Move.HANDOFF
        and understanding.is_question
        and not understanding.rejected
        and not understanding.evidence
    ):
        escalation = actions.escalate_question(
            conn,
            conversation,
            turn.text,
            product_id=context.focus_product_id or understanding.product_id,
            turn_key=turn.turn_key,
        )
        if escalation is not None:
            escalation_id = int(escalation["id"])
            tools = replace(
                tools,
                evidence=tuple(tools.evidence) + ("escalations.create",),
                data={
                    **tools.data,
                    "escalation": {
                        "id": escalation["id"],
                        "product_id": escalation["product_id"],
                        "status": escalation["status"],
                    },
                },
            )

    if decision.move == Move.CONFIRM_SALE and context.pending_offer is not None:
        slots = actions.sale_slots(conn, conversation, facts)
        missing = actions.missing_sale_fields(slots)
        if missing:
            understanding = replace(
                understanding, missing_fields=tuple(missing)
            )
            decision = replace(
                decision,
                move=Move.ASK_DATA,
                mode_after=Mode.CLOSING,
                reason="missing sale data",
            )
        else:
            offer = context.pending_offer
            try:
                sale, deal, _created = actions.confirm_sale(
                    conn,
                    conversation,
                    product_id=int(offer["product_id"]),
                    quantity=int(
                        understanding.quantity or offer.get("quantity") or 1
                    ),
                    slots=slots,
                    turn_key=turn.turn_key,
                )
            except Invalid as exc:
                sale_error = actions.sale_error_code(exc)
                decision = replace(
                    decision,
                    move=Move.HANDOFF,
                    mode_after=Mode.HANDOFF,
                    reason=f"sale failed: {sale_error}",
                )
                tools = replace(
                    tools,
                    data={**tools.data, "sale_error": sale_error},
                )
            else:
                context = replace(
                    context, pending_offer=None, deal_id=int(deal["id"])
                )
                tools = replace(
                    tools,
                    evidence=tuple(tools.evidence) + ("sales.create_sale",),
                    data={**tools.data, "sale": sale},
                )
                events.append_event(
                    conn,
                    turn.conversation_id,
                    "offer_cleared",
                    {},
                    actor="bot",
                    deal_id=int(deal["id"]),
                    idempotency_key=f"{turn.turn_key}:offer-clear",
                )

    if decision.move == Move.RESPECT_REJECTION:
        if context.pending_offer is not None:
            events.append_event(
                conn,
                turn.conversation_id,
                "offer_cleared",
                {},
                actor="bot",
                deal_id=context.deal_id,
                idempotency_key=f"{turn.turn_key}:offer-clear",
            )
            context = replace(context, pending_offer=None)
        actions.close_deal_lost(conn, context.deal_id, "customer rejected")

    if sale_error is not None:
        reply = actions.sale_error_reply(sale_error)
    else:
        reply = await compose(context, understanding, decision, tools)
    state_payload: dict[str, Any] = {"mode": decision.mode_after.value}
    if sale is not None:
        state_payload["focus_product_id"] = None
    elif context.focus_product_id is not None:
        state_payload["focus_product_id"] = context.focus_product_id
    events.append_event(
        conn,
        turn.conversation_id,
        "state_changed",
        state_payload,
        actor="bot",
        idempotency_key=f"{turn.turn_key}:state",
    )
    events.append_event(
        conn,
        turn.conversation_id,
        "message_outbound",
        {"text": reply},
        actor="bot",
        idempotency_key=f"{turn.turn_key}:out",
    )
    projected = state.project(conn, turn.conversation_id)
    message = outbox.enqueue(
        conn,
        conversation_id=turn.conversation_id,
        channel=turn.channel,
        account_id=turn.account_id,
        thread_id=turn.thread_id or str(turn.conversation_id),
        kind="text",
        payload={"text": reply},
        idempotency_key=outbox_key,
    )
    return TurnResult(
        conversation_id=turn.conversation_id,
        reply=reply,
        decision=decision,
        state=projected,
        outbox_id=int(message["id"]),
        escalation_id=escalation_id,
        sale_id=int(sale["id"]) if sale is not None else None,
        order_code=sale["order_code"] if sale is not None else None,
        sale_status=sale["status"] if sale is not None else None,
        sale_error=sale_error,
        tools=tools,
    )
