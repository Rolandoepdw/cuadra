"""Bridge from the v1 turn lifecycle to the v2 runtime.

The turn row, debounce, claim and retry logic stay in `ai.handlers`; this module
only runs the v2 engine and stores its outbound message for the dashboard.
Delivery remains the v2 outbox worker's job.
"""

from __future__ import annotations

import time

from cuadra import config
from cuadra.agent import adapters, runtime
from cuadra.agent.runtime import TurnInput
from cuadra.ai import queue
from cuadra.domain import conversations, turns


def _turn_text(conn, turn: dict) -> str:
    messages = conversations.get_messages(conn, turns.message_ids(turn))
    parts = []
    for message in messages:
        if message["direction"] != "INBOUND":
            continue
        body = (message["body"] or "").strip()
        if body:
            parts.append(body)
        elif message["type"] == "image":
            parts.append("[imagen enviada]")
        elif message["type"] == "audio":
            parts.append("[audio]")
    return "\n".join(parts).strip()


def _ensure_job(conn, job_type: str, payload: dict, key: str, priority: int) -> None:
    """Queue one domain job unless the same id is already pending or running."""
    row = conn.execute(
        """SELECT 1 FROM jobs
            WHERE type = ? AND status IN ('PENDING', 'IN_PROGRESS')
              AND json_extract(payload_json, ?) = ?
            LIMIT 1""",
        (job_type, f"$.{key}", payload[key]),
    ).fetchone()
    if row is None:
        queue.enqueue(job_type, payload, priority=priority)


def _queue_followups(conn, conversation_id: int, result) -> None:
    """Hand sales and escalations to the existing TCP job handlers."""
    if result is None:
        return
    if result.escalation_id is not None:
        _ensure_job(
            conn,
            "send_escalation",
            {"escalation_id": int(result.escalation_id)},
            "escalation_id",
            config.PRIORITY_TCP,
        )

    sale_id = result.sale_id
    sale_status = result.sale_status
    if sale_id is None:
        # A retried turn may return the existing outbox without the original
        # result; recover a sale that still needs its TCP dispatch.
        row = conn.execute(
            """SELECT id, status FROM sales
                WHERE conversation_id = ? AND status = 'PENDING_DISPATCH'
                ORDER BY id DESC LIMIT 1""",
            (conversation_id,),
        ).fetchone()
        if row is not None:
            sale_id = int(row["id"])
            sale_status = row["status"]
    if sale_id is not None and sale_status == "PENDING_DISPATCH":
        _ensure_job(
            conn,
            "dispatch_sale",
            {"sale_id": int(sale_id)},
            "sale_id",
            config.PRIORITY_TCP,
        )


async def handle_turn(conn, conversation, turn: dict):
    """Run one v2 turn and persist the outbound message on the v1 turn row."""
    started = time.perf_counter()
    text = _turn_text(conn, turn) or "[mensaje sin texto]"
    understand, run_tools, compose = adapters.build_adapters(
        conn, conversation, text
    )
    result = await runtime.handle_turn(
        conn,
        TurnInput(
            conversation_id=int(conversation["id"]),
            text=text,
            turn_key=f"turn:{turn['id']}",
            channel=str(conversation["channel"]),
            account_id=conversation.get("identity") or "userbot",
            thread_id=str(conversation["id"]),
        ),
        understand=understand,
        run_tools=run_tools,
        compose=compose,
    )
    latency_ms = int((time.perf_counter() - started) * 1000)
    outbound = conversations.add_message(
        conn,
        int(conversation["id"]),
        "OUTBOUND",
        "bot",
        body=result.reply,
        latency_ms=latency_ms,
        external_id=f"turn:{turn['id']}",
    )
    turns.set_reply_message(conn, int(turn["id"]), int(outbound["id"]))
    turns.mark_done(conn, int(turn["id"]))
    _queue_followups(conn, int(conversation["id"]), result)
    return result
