"""V2 domain actions behind the pure policy.

The runtime owns the turn; these functions only translate a decided move into
an idempotent domain write. Deals are commercial focus, while sales and
escalations remain the financial/operational authorities.
"""

from __future__ import annotations

from cuadra.agent import events
from cuadra.domain import catalog, deals, escalations


def ensure_deal(
    conn,
    *,
    customer_id: int,
    product_id: int | None,
    quantity: int = 1,
    channel_focus: str | None = None,
) -> tuple[dict, bool]:
    """Reuse the active deal for this customer/product or open one."""
    existing = deals.find_active_deal(conn, customer_id, product_id)
    if existing is not None:
        return existing, False
    deal = deals.create_deal(
        conn,
        customer_id=customer_id,
        product_id=product_id,
        quantity=max(1, int(quantity or 1)),
        channel_focus=channel_focus,
        stage="DISCOVERY",
    )
    return deal, True


def escalate_question(
    conn,
    conversation: dict,
    text: str,
    *,
    product_id: int | None,
    turn_key: str,
) -> dict | None:
    """Open one escalation for an unanswered question, linked to its deal.

    `escalations.create` already deduplicates an identical pending question;
    the deal and the ledger keys make the retry idempotent end to end.
    """
    if product_id is None:
        return None
    try:
        product = catalog.get_product(conn, int(product_id))
    except catalog.NotFound:
        return None

    escalation, _created = escalations.create(
        conn,
        conversation_id=int(conversation["id"]),
        supplier_id=int(product["supplier_id"]),
        question=text,
        product_id=int(product_id),
    )
    deal, _deal_created = ensure_deal(
        conn,
        customer_id=int(conversation["customer_id"]),
        product_id=int(product_id),
        quantity=1,
        channel_focus=conversation.get("channel"),
    )
    with conn:
        conn.execute(
            "UPDATE escalations SET deal_id = ? WHERE id = ? AND deal_id IS NULL",
            (deal["id"], escalation["id"]),
        )
    escalation = escalations.get(conn, int(escalation["id"]))
    events.append_event(
        conn,
        int(conversation["id"]),
        "deal_linked",
        {"deal_id": deal["id"], "product_id": product_id},
        actor="system",
        deal_id=int(deal["id"]),
        idempotency_key=f"{turn_key}:deal",
    )
    events.append_event(
        conn,
        int(conversation["id"]),
        "handoff_started",
        {
            "escalation_id": escalation["id"],
            "product_id": product_id,
            "supplier_id": product["supplier_id"],
            "question": text,
        },
        actor="system",
        deal_id=int(deal["id"]),
        idempotency_key=f"{turn_key}:handoff",
    )
    return escalation
