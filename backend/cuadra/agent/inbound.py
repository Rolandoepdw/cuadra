"""Bridge from the v1 turn lifecycle to the v2 runtime.

The turn row, debounce, claim and retry logic stay in `ai.handlers`; this module
only runs the v2 engine and stores its outbound message for the dashboard.
Delivery remains the v2 outbox worker's job.
"""

from __future__ import annotations

import time

from cuadra.agent import adapters, runtime
from cuadra.agent.runtime import TurnInput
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
    return result
