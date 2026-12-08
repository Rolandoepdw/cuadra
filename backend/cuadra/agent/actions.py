"""V2 domain actions behind the pure policy.

The runtime owns the turn; these functions only translate a decided move into
an idempotent domain write. Deals are commercial focus, while sales and
escalations remain the financial/operational authorities.
"""

from __future__ import annotations

from cuadra.ai import memory
from cuadra.agent import events
from cuadra.domain import catalog, conversations, deals, escalations, sales
from cuadra.domain.errors import Invalid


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
    current = conversations.get_conversation(conn, int(conversation["id"]))
    if current["status"] == "ACTIVE":
        conversations.set_status(conn, int(conversation["id"]), "WAITING_TCP")
    return escalation


def sale_slots(conn, conversation: dict, facts: dict | None = None) -> dict:
    """Resolve the four fields a sale needs, using pinned facts then profile."""
    values = facts if facts is not None else memory.facts_map(
        conn, int(conversation["id"])
    )
    customer = conversations.get_customer(conn, int(conversation["customer_id"]))
    return {
        "recipient_name": values.get(memory.FACT_CUSTOMER_NAME)
        or (customer.get("name") or "").strip()
        or None,
        "delivery_zone": values.get(memory.FACT_ZONE),
        "delivery_address": values.get(memory.FACT_ADDRESS),
        "customer_phone": values.get(memory.FACT_PHONE),
    }


def missing_sale_fields(slots: dict) -> list[str]:
    """Canonical field names, in the order the bot should ask for them."""
    return [
        key
        for key in ("recipient_name", "delivery_zone", "delivery_address", "customer_phone")
        if not slots.get(key)
    ]


def open_offer(
    conn,
    conversation: dict,
    product: dict,
    *,
    quantity: int,
    turn_key: str,
) -> tuple[dict, dict]:
    """Persist the offer and its active deal; both steps are idempotent."""
    amount = max(1, int(quantity or 1))
    deal, _created = ensure_deal(
        conn,
        customer_id=int(conversation["customer_id"]),
        product_id=int(product["id"]),
        quantity=amount,
        channel_focus=conversation.get("channel"),
    )
    offer = {
        "product_id": int(product["id"]),
        "product_name": product["name"],
        "quantity": amount,
        "price": product["price"],
        "currency": product["currency"],
    }
    events.append_event(
        conn,
        int(conversation["id"]),
        "deal_linked",
        {"deal_id": deal["id"], "product_id": product["id"]},
        actor="bot",
        deal_id=int(deal["id"]),
        idempotency_key=f"{turn_key}:deal",
    )
    events.append_event(
        conn,
        int(conversation["id"]),
        "offer_set",
        {"offer": offer},
        actor="bot",
        deal_id=int(deal["id"]),
        idempotency_key=f"{turn_key}:offer",
    )
    return offer, deal


def confirm_sale(
    conn,
    conversation: dict,
    *,
    product_id: int,
    quantity: int,
    slots: dict,
    turn_key: str,
) -> tuple[dict, dict, bool]:
    """Create the sale once, attach it to the active deal and win the deal."""
    existing = sales.active_sale_for_conversation(conn, int(conversation["id"]))
    if existing is not None and int(existing["product_id"]) == int(product_id):
        if existing.get("deal_id") is not None:
            return existing, deals.get_deal(conn, int(existing["deal_id"])), False
        deal, _created = ensure_deal(
            conn,
            customer_id=int(conversation["customer_id"]),
            product_id=int(product_id),
            quantity=int(existing["quantity"]),
            channel_focus=conversation.get("channel"),
        )
        deals.attach_sale(conn, int(deal["id"]), int(existing["id"]))
        existing = sales.get_sale(conn, int(existing["id"]))
        return existing, deal, False

    sale = sales.create_sale(
        conn,
        conversation_id=int(conversation["id"]),
        customer_id=int(conversation["customer_id"]),
        product_id=int(product_id),
        quantity=max(1, int(quantity or 1)),
        recipient_name=slots.get("recipient_name"),
        delivery_zone=slots.get("delivery_zone"),
        delivery_address=slots.get("delivery_address"),
        customer_phone=slots.get("customer_phone"),
        source="bot",
    )
    deal, _created = ensure_deal(
        conn,
        customer_id=int(conversation["customer_id"]),
        product_id=int(product_id),
        quantity=int(sale["quantity"]),
        channel_focus=conversation.get("channel"),
    )
    deal = deals.attach_sale(conn, int(deal["id"]), int(sale["id"]))
    sale = sales.get_sale(conn, int(sale["id"]))
    events.append_event(
        conn,
        int(conversation["id"]),
        "sale_created",
        {
            "sale_id": sale["id"],
            "order_code": sale["order_code"],
            "amount": sale["amount"],
            "currency": sale["currency"],
            "status": sale["status"],
            "deal_id": deal["id"],
        },
        actor="bot",
        deal_id=int(deal["id"]),
        idempotency_key=f"{turn_key}:sale",
    )
    return sale, deal, True


def close_deal_lost(conn, deal_id: int | None, reason: str) -> dict | None:
    """Close an active deal as lost; terminal deals are left untouched."""
    if deal_id is None:
        return None
    deal = deals.get_deal(conn, int(deal_id))
    if deal["status"] not in ("OPEN", "HANDOFF"):
        return deal
    return deals.transition(conn, int(deal_id), "LOST", reason=reason)


_SALE_ERROR_CODES = (
    ("not enough stock", "stock"),
    ("product does not deliver to this zone", "coverage"),
    ("unknown zone", "zone"),
    ("recipient name is required", "data"),
    ("delivery address is too vague", "data"),
    ("invalid customer phone", "data"),
    ("product is not sellable", "unavailable"),
    ("supplier is inactive", "unavailable"),
    ("another sale is already open", "conflict"),
)

_SALE_ERROR_REPLIES = {
    "stock": (
        "No hay unidades suficientes de ese producto en este momento. "
        "¿Quieres que ajuste la cantidad o te proponga una alternativa?"
    ),
    "coverage": (
        "Ese producto no tiene entrega confirmada en esa zona. "
        "Puedo verificarlo con el almacén o proponerte otra opción."
    ),
    "zone": "No pude validar la zona de entrega. ¿Me la confirmas con el nombre exacto?",
    "data": (
        "Necesito confirmar nombre, zona, dirección y teléfono "
        "antes de cerrar el pedido."
    ),
    "unavailable": (
        "Ese producto no está disponible para venta ahora mismo. "
        "Te propongo una alternativa."
    ),
    "conflict": (
        "Ya tienes un pedido abierto. ¿Quieres que lo revise antes de crear otro?"
    ),
    "failed": (
        "No pude cerrar el pedido en este momento. Lo verifico y te confirmo."
    ),
}


def sale_error_code(exc: Invalid) -> str:
    """Map a domain validation message to a stable, user-safe code."""
    message = str(exc).strip()
    for prefix, code in _SALE_ERROR_CODES:
        if message.startswith(prefix):
            return code
    return "failed"


def sale_error_reply(code: str) -> str:
    """Deterministic reply for a failed sale; never asks the model to invent."""
    return _SALE_ERROR_REPLIES.get(code, _SALE_ERROR_REPLIES["failed"])
