"""Live v2 smoke against the operator's own Telegram chat.

The script uses a temporary database and points both the customer and supplier
to the connected account, so no real customer or supplier is contacted. It runs
a deterministic sale flow (offer, data capture, confirmation, TCP dispatch,
escalation) and then one turn with the real model.

Usage (from backend/):

    .venv\\Scripts\\python.exe scripts/smoke_v2_selfchat.py --confirm-live
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from cuadra import config, db, instance  # noqa: E402
from cuadra.agent import adapters, worker  # noqa: E402
from cuadra.agent.contracts import Intent, Understanding  # noqa: E402
from cuadra.agent.runtime import ToolSnapshot  # noqa: E402
from cuadra.ai import handlers, llm_profiles, queue  # noqa: E402
from cuadra.channels import telegram_user  # noqa: E402
from cuadra.domain import conversations, turns  # noqa: E402


def _past() -> datetime:
    return datetime.now(timezone.utc) - timedelta(seconds=30)


def _new_turn(conn, conversation, text: str) -> dict:
    message = conversations.add_message(
        conn,
        int(conversation["id"]),
        "INBOUND",
        "customer",
        body=text,
    )
    return turns.upsert_open_turn(
        conn,
        int(conversation["id"]),
        int(message["id"]),
        due_at=_past(),
    )


async def _flush(conn) -> list[str]:
    sent = []

    async def send(message):
        await asyncio.sleep(1.2)
        provider_id = await worker.telegram_sender(conn)(message)
        sent.append(str((message.get("payload") or {}).get("text") or ""))
        return provider_id

    await worker.deliver_due(conn, send=send, limit=20)
    return sent


async def _process_job(job_type: str) -> None:
    for _ in range(5):
        conn = db.connect()
        try:
            row = conn.execute(
                """SELECT * FROM jobs
                    WHERE type = ? AND status IN ('PENDING', 'IN_PROGRESS')
                    ORDER BY id LIMIT 1""",
                (job_type,),
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            return
        await queue._process(dict(row))
        conn = db.connect()
        try:
            status = conn.execute(
                "SELECT status FROM jobs WHERE id = ?", (row["id"],)
            ).fetchone()
        finally:
            conn.close()
        if status is not None and status["status"] == "COMPLETED":
            return
        await asyncio.sleep(1.5)
    raise RuntimeError(f"{job_type} did not complete")


async def _scripted_turn(conn, conversation, text, understanding, reply, tools=None):
    def factory(_conn, _conversation, _text):
        async def understand(_context, _text):
            return understanding

        async def run_tools(context, current):
            if tools is not None:
                return tools
            return await adapters.build_tools(_conn, conversation)(context, current)

        async def compose(_context, _understanding, _decision, _tools):
            return reply

        return understand, run_tools, compose

    turn = _new_turn(conn, conversation, text)
    with patch(
        "cuadra.agent.inbound.adapters.build_adapters",
        side_effect=factory,
    ):
        await handlers.process_turn({"turn_id": turn["id"]})
    return await _flush(conn)


def _seed_model(conn, profile) -> None:
    """Copy the active model into the temporary catalog for the live turn."""
    kind = "local" if profile.mode == llm_profiles.LOCAL else profile.provider
    cur = conn.execute(
        """INSERT INTO llm_providers
           (name, kind, base_url, api_key, enabled)
           VALUES ('Smoke Model', ?, ?, ?, 1)""",
        (kind, profile.base_url, profile.api_key),
    )
    conn.execute(
        """INSERT INTO llm_models
           (provider_id, model_id, display_name, visible, available,
            priority, pinned)
           VALUES (?, ?, ?, 1, 1, 10, 0)""",
        (cur.lastrowid, profile.model, profile.model),
    )
    conn.commit()


async def _seed(conn, own_id: str) -> tuple[dict, dict]:
    conn.execute(
        """INSERT INTO suppliers
           (id, name, telegram_id, telegram_peer_id, delivery_zone)
           VALUES (1, 'Smoke TCP', ?, ?, 'La Habana')""",
        (own_id, own_id),
    )
    conn.execute("INSERT INTO zones (id, name, active) VALUES (1, 'Playa', 1)")
    conn.execute(
        "INSERT INTO supplier_delivery_zones (supplier_id, zone_id) VALUES (1, 1)"
    )
    conn.execute(
        """INSERT INTO products
           (id, supplier_id, name, description, price, currency, commission,
            commission_currency, commission_type, stock, stock_reserved,
            status, specifications_json)
           VALUES (1, 1, 'Laptop Smoke', 'Laptop de prueba', 100.0, 'USD',
                   1.0, 'USD', 'FIXED', 3, 0, 'ACTIVE',
                   '{"garantia": "3 meses"}')"""
    )
    conn.commit()
    customer = conversations.get_or_create_customer(
        conn, "telegram", own_id, "Smoke Self"
    )
    conversation = conversations.get_or_create_open_conversation(
        conn, int(customer["id"]), "telegram", identity="userbot"
    )
    return customer, conversation


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--confirm-live",
        action="store_true",
        help="required: send real Telegram messages to the connected account",
    )
    args = parser.parse_args()
    if not args.confirm_live:
        print("Refusing to send without --confirm-live")
        return 2

    instance.acquire()
    real_conn = db.connect()
    try:
        real_profile = llm_profiles.profile(conn=real_conn)
    finally:
        real_conn.close()
    old_db = config.DB_PATH
    old_engine = config.AGENT_ENGINE
    config.AGENT_ENGINE = "v2"
    tmp = tempfile.TemporaryDirectory()
    config.DB_PATH = Path(tmp.name) / "smoke.db"
    try:
        await telegram_user.start()
        status = telegram_user.status()
        if not status.get("connected") or not status.get("user_id"):
            print(f"Telegram is not connected: {status}")
            return 1
        own_id = str(status["user_id"])
        print(f"connected as @{status.get('username') or '?'} (id {own_id})")
        print(f"temporary database: {config.DB_PATH}")

        conn = db.connect()
        try:
            db.apply_migrations(conn)
            _seed_model(conn, real_profile)
            customer, conversation = await _seed(conn, own_id)
            handlers.register()

            sent = []
            sent += await _scripted_turn(
                conn,
                conversation,
                "Quiero la laptop",
                Understanding(intent=Intent.BUY, product_query="laptop", quantity=1),
                "La Laptop Smoke cuesta 100 USD.",
            )
            sent += await _scripted_turn(
                conn,
                conversation,
                "Me llamo Smoke Self, zona Playa, Calle 1 #2, "
                "mi teléfono es 55500001",
                Understanding(),
                "¿Confirmas el pedido?",
            )
            sent += await _scripted_turn(
                conn,
                conversation,
                "Sí, dale",
                Understanding(intent=Intent.OTHER, confirms=True),
                "Pedido confirmado.",
            )
            await _process_job("dispatch_sale")
            sent += await _scripted_turn(
                conn,
                conversation,
                "¿La laptop tiene garantía de 2 años?",
                Understanding(
                    intent=Intent.PRICE,
                    is_question=True,
                    needs_evidence=True,
                ),
                "Déjame confirmarlo con el almacén.",
                tools=ToolSnapshot(data={"focus_product_id": 1}),
            )
            await _process_job("send_escalation")

            sale = conn.execute("SELECT * FROM sales").fetchone()
            escalation = conn.execute("SELECT * FROM escalations").fetchone()
            print(
                "sale="
                + (
                    f"{sale['order_code']} {sale['status']} tcp={sale['tcp_message_id']}"
                    if sale is not None
                    else "none"
                )
            )
            print(
                "escalation="
                + (
                    f"#{escalation['id']} sent={bool(escalation['tcp_message_sent'])}"
                    if escalation is not None
                    else "none"
                )
            )
            print(f"customer messages sent: {len(sent)}")
            for text in sent:
                print(f"  -> {text}")

            conversations.set_status(conn, int(conversation["id"]), "CLOSED")
            real_conversation = conversations.get_or_create_open_conversation(
                conn, int(customer["id"]), "telegram", identity="userbot"
            )
            real_turn = _new_turn(
                conn, real_conversation, "Hola, ¿tienes laptops disponibles?"
            )
            await handlers.process_turn({"turn_id": real_turn["id"]})
            real_sent = await _flush(conn)
            print(f"real-model messages sent: {len(real_sent)}")
            for text in real_sent:
                print(f"  -> {text}")
        finally:
            conn.close()
        return 0
    finally:
        await telegram_user.stop()
        config.DB_PATH = old_db
        config.AGENT_ENGINE = old_engine
        tmp.cleanup()
        instance.release()
        print("stopped; temporary database removed")


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
