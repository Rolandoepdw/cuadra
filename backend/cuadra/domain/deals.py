"""Commercial deals for the v2 runtime.

A deal is the commercial focus (customer + product + quantity). It never owns
price, stock or money: `sales` remains the financial authority. A deal is won
only when it is explicitly linked to a sale.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from cuadra.domain import catalog, conversations, sales
from cuadra.domain.errors import Invalid, NotFound

STATUSES = ("OPEN", "WON", "LOST", "CANCELLED", "HANDOFF")
ACTIVE_STATUSES = ("OPEN", "HANDOFF")
TRANSITIONS = {
    "OPEN": frozenset({"WON", "LOST", "CANCELLED", "HANDOFF"}),
    "HANDOFF": frozenset({"OPEN", "WON", "LOST", "CANCELLED"}),
    "WON": frozenset(),
    "LOST": frozenset(),
    "CANCELLED": frozenset(),
}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _context(value) -> dict:
    return dict(value) if isinstance(value, dict) else {}


def _row_to_deal(row) -> dict:
    deal = dict(row)
    deal["context"] = json.loads(deal.pop("context_json") or "{}")
    return deal


def get_deal(conn, deal_id: int) -> dict:
    row = conn.execute("SELECT * FROM deals WHERE id = ?", (deal_id,)).fetchone()
    if row is None:
        raise NotFound(f"deal {deal_id} not found")
    return _row_to_deal(row)


def create_deal(
    conn,
    *,
    customer_id: int,
    product_id: int | None,
    quantity: int = 1,
    channel_focus: str | None = None,
    context: dict | None = None,
    stage: str = "DISCOVERY",
) -> dict:
    amount = int(quantity or 0)
    if amount <= 0:
        raise Invalid("quantity must be positive")
    conversations.get_customer(conn, customer_id)
    if product_id is not None:
        catalog.get_product(conn, product_id)
    with conn:
        cur = conn.execute(
            """INSERT INTO deals
               (customer_id, product_id, quantity, stage, status, channel_focus,
                context_json, created_at, updated_at)
               VALUES (?, ?, ?, ?, 'OPEN', ?, ?, ?, ?)""",
            (
                customer_id,
                product_id,
                amount,
                stage,
                channel_focus,
                json.dumps(_context(context), ensure_ascii=False, separators=(",", ":")),
                _now(),
                _now(),
            ),
        )
    return get_deal(conn, int(cur.lastrowid))


def list_deals(
    conn,
    *,
    customer_id: int | None = None,
    status: str | None = None,
    limit: int = 100,
) -> list[dict]:
    where = []
    args: list = []
    if customer_id is not None:
        where.append("customer_id = ?")
        args.append(customer_id)
    if status:
        where.append("status = ?")
        args.append(status)
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    rows = conn.execute(
        f"SELECT * FROM deals {clause} ORDER BY id DESC LIMIT ?",
        (*args, max(1, int(limit))),
    ).fetchall()
    return [_row_to_deal(row) for row in rows]


def find_active_deal(
    conn, customer_id: int, product_id: int | None = None
) -> dict | None:
    where = ["customer_id = ?", "status IN ('OPEN', 'HANDOFF')"]
    args: list = [customer_id]
    if product_id is not None:
        where.append("product_id = ?")
        args.append(product_id)
    row = conn.execute(
        f"SELECT * FROM deals WHERE {' AND '.join(where)} "
        "ORDER BY updated_at DESC, id DESC LIMIT 1",
        args,
    ).fetchone()
    return _row_to_deal(row) if row else None


def set_stage(conn, deal_id: int, stage: str) -> dict:
    get_deal(conn, deal_id)
    with conn:
        conn.execute(
            "UPDATE deals SET stage = ?, updated_at = ? WHERE id = ?",
            (stage, _now(), deal_id),
        )
    return get_deal(conn, deal_id)


def update_context(conn, deal_id: int, patch: dict) -> dict:
    deal = get_deal(conn, deal_id)
    context = {**deal["context"], **_context(patch)}
    with conn:
        conn.execute(
            "UPDATE deals SET context_json = ?, updated_at = ? WHERE id = ?",
            (
                json.dumps(context, ensure_ascii=False, separators=(",", ":")),
                _now(),
                deal_id,
            ),
        )
    return get_deal(conn, deal_id)


def transition(
    conn,
    deal_id: int,
    status: str,
    *,
    stage: str | None = None,
    reason: str | None = None,
) -> dict:
    deal = get_deal(conn, deal_id)
    current = deal["status"]
    if status not in STATUSES:
        raise Invalid(f"unknown deal status: {status}")
    if status == current:
        return deal
    if status not in TRANSITIONS.get(current, frozenset()):
        raise Invalid(f"cannot move deal from {current} to {status}")

    next_stage = stage
    if next_stage is None:
        if status == "WON":
            next_stage = "POST_SALE"
        elif status in ("LOST", "CANCELLED"):
            next_stage = "CLOSED"
        elif status == "HANDOFF":
            next_stage = "HANDOFF"
    context = dict(deal["context"])
    if reason:
        context["outcome_reason"] = reason
    with conn:
        conn.execute(
            """UPDATE deals
                  SET status = ?, stage = COALESCE(?, stage),
                      context_json = ?, updated_at = ?
                WHERE id = ?""",
            (
                status,
                next_stage,
                json.dumps(context, ensure_ascii=False, separators=(",", ":")),
                _now(),
                deal_id,
            ),
        )
    return get_deal(conn, deal_id)


def attach_sale(conn, deal_id: int, sale_id: int) -> dict:
    """Link a sale and win the deal. Idempotent for the same sale."""
    deal = get_deal(conn, deal_id)
    sale = sales.get_sale(conn, sale_id)
    if sale.get("deal_id") not in (None, deal_id):
        raise Invalid("sale is already linked to another deal")
    if int(sale["customer_id"]) != int(deal["customer_id"]):
        raise Invalid("sale customer does not match the deal")
    if deal["product_id"] is not None and int(sale["product_id"]) != int(deal["product_id"]):
        raise Invalid("sale product does not match the deal")
    if deal["status"] == "WON":
        if sale.get("deal_id") == deal_id:
            return deal
        raise Invalid("deal is already won")
    if deal["status"] not in ACTIVE_STATUSES:
        raise Invalid(f"cannot attach a sale to a {deal['status']} deal")

    with conn:
        conn.execute("UPDATE sales SET deal_id = ? WHERE id = ?", (deal_id, sale_id))
        conn.execute(
            """UPDATE deals
                  SET status = 'WON', stage = 'POST_SALE', updated_at = ?
                WHERE id = ?""",
            (_now(), deal_id),
        )
    return get_deal(conn, deal_id)
