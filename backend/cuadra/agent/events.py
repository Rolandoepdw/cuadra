"""Append-only conversation ledger for the v2 runtime."""

from __future__ import annotations

import json
import sqlite3

EVENT_TYPES = frozenset(
    {
        "conversation_opened",
        "message_inbound",
        "message_outbound",
        "state_changed",
        "deal_linked",
        "facts_updated",
        "offer_set",
        "offer_cleared",
        "handoff_started",
        "handoff_resolved",
        "sale_created",
        "conversation_closed",
        "guardrail_violation",
        "composer_failed",
    }
)

ACTORS = frozenset({"customer", "bot", "tcp", "operator", "scheduler", "system"})


def _row_to_event(row) -> dict:
    event = dict(row)
    event["payload"] = json.loads(event.pop("payload_json") or "{}")
    return event


def get_event(conn, event_id: int) -> dict | None:
    row = conn.execute(
        "SELECT * FROM conversation_events WHERE id = ?", (event_id,)
    ).fetchone()
    return _row_to_event(row) if row else None


def get_event_by_key(conn, idempotency_key: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM conversation_events WHERE idempotency_key = ?",
        (idempotency_key,),
    ).fetchone()
    return _row_to_event(row) if row else None


def list_events(
    conn,
    conversation_id: int,
    *,
    after_id: int = 0,
    limit: int | None = None,
) -> list[dict]:
    sql = """SELECT * FROM conversation_events
              WHERE conversation_id = ? AND id > ?
              ORDER BY id ASC"""
    params: list = [conversation_id, after_id]
    if limit is not None:
        sql += " LIMIT ?"
        params.append(max(1, int(limit)))
    rows = conn.execute(sql, tuple(params)).fetchall()
    return [_row_to_event(row) for row in rows]


def append_event(
    conn,
    conversation_id: int,
    event_type: str,
    payload: dict | None = None,
    *,
    actor: str = "system",
    deal_id: int | None = None,
    trace_id: str | None = None,
    schema_version: int = 1,
    idempotency_key: str | None = None,
) -> dict:
    """Append one typed event. A repeated idempotency key returns the first row."""
    if event_type not in EVENT_TYPES:
        raise ValueError(f"unknown event type: {event_type}")
    if actor not in ACTORS:
        raise ValueError(f"unknown actor: {actor}")
    if payload is None:
        payload = {}
    if not isinstance(payload, dict):
        raise ValueError("event payload must be an object")
    if idempotency_key:
        existing = get_event_by_key(conn, idempotency_key)
        if existing is not None:
            return existing

    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    try:
        with conn:
            cur = conn.execute(
                """INSERT INTO conversation_events
                   (conversation_id, deal_id, type, payload_json, actor, trace_id,
                    schema_version, idempotency_key)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    int(conversation_id),
                    deal_id,
                    event_type,
                    body,
                    actor,
                    trace_id,
                    int(schema_version),
                    idempotency_key,
                ),
            )
    except sqlite3.IntegrityError:
        # A concurrent writer won the same key. Idempotency still wins.
        if idempotency_key:
            existing = get_event_by_key(conn, idempotency_key)
            if existing is not None:
                return existing
        raise
    return get_event(conn, int(cur.lastrowid))
