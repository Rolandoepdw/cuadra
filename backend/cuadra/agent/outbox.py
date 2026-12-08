"""Idempotent outbox for v2 channel delivery."""

from __future__ import annotations

import json
from datetime import datetime, timezone

from cuadra import config
from cuadra.domain.errors import Invalid, NotFound


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _row_to_message(row) -> dict:
    message = dict(row)
    message["payload"] = json.loads(message.pop("payload_json") or "{}")
    return message


def get_message(conn, message_id: int) -> dict:
    row = conn.execute("SELECT * FROM outbox WHERE id = ?", (message_id,)).fetchone()
    if row is None:
        raise NotFound(f"outbox message {message_id} not found")
    return _row_to_message(row)


def get_by_key(conn, idempotency_key: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM outbox WHERE idempotency_key = ?", (idempotency_key,)
    ).fetchone()
    return _row_to_message(row) if row else None


def list_outbox(conn, status: str | None = None, limit: int = 100) -> list[dict]:
    if status:
        rows = conn.execute(
            "SELECT * FROM outbox WHERE status = ? ORDER BY id LIMIT ?",
            (status, max(1, int(limit))),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM outbox ORDER BY id LIMIT ?", (max(1, int(limit)),)
        ).fetchall()
    return [_row_to_message(row) for row in rows]


def enqueue(
    conn,
    *,
    conversation_id: int | None,
    channel: str,
    account_id: str | None,
    thread_id: str | None,
    kind: str,
    payload: dict,
    idempotency_key: str,
    max_attempts: int = 3,
    next_attempt_at: str | None = None,
) -> dict:
    if not channel.strip() or not kind.strip() or not idempotency_key.strip():
        raise Invalid("channel, kind and idempotency_key are required")
    if not isinstance(payload, dict):
        raise Invalid("payload must be an object")
    if int(max_attempts) <= 0:
        raise Invalid("max_attempts must be positive")
    existing = conn.execute(
        "SELECT * FROM outbox WHERE idempotency_key = ?", (idempotency_key,)
    ).fetchone()
    if existing is not None:
        return _row_to_message(existing)
    with conn:
        cur = conn.execute(
            """INSERT INTO outbox
               (conversation_id, channel, account_id, thread_id, kind,
                payload_json, idempotency_key, status, attempts, max_attempts,
                next_attempt_at, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'PENDING', 0, ?, ?, ?, ?)""",
            (
                conversation_id,
                channel,
                account_id,
                thread_id,
                kind,
                json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                idempotency_key,
                int(max_attempts),
                next_attempt_at,
                _now(),
                _now(),
            ),
        )
    return get_message(conn, int(cur.lastrowid))


def claim_next(
    conn,
    *,
    now: str | None = None,
    stale_after_s: int = 300,
) -> dict | None:
    """Claim one due message, recovering stale SENDING rows."""
    stamp = now or _now()
    with conn:
        conn.execute(
            """UPDATE outbox
                  SET status = 'PENDING', updated_at = ?
                WHERE status = 'SENDING'
                  AND updated_at < datetime(?, ?)""",
            (stamp, stamp, f"-{max(1, int(stale_after_s))} seconds"),
        )
        row = conn.execute(
            """SELECT id FROM outbox
                WHERE status = 'PENDING'
                  AND (next_attempt_at IS NULL OR next_attempt_at <= ?)
                ORDER BY id ASC
                LIMIT 1""",
            (stamp,),
        ).fetchone()
        if row is None:
            return None
        moved = conn.execute(
            """UPDATE outbox
                  SET status = 'SENDING', updated_at = ?
                WHERE id = ? AND status = 'PENDING'""",
            (stamp, row["id"]),
        )
        if moved.rowcount != 1:
            return None
    return get_message(conn, int(row["id"]))


def mark_sent(
    conn, message_id: int, provider_message_id: str | None = None
) -> dict:
    message = get_message(conn, message_id)
    if message["status"] != "SENDING":
        raise Invalid(f"cannot mark a {message['status']} message as sent")
    with conn:
        conn.execute(
            """UPDATE outbox
                  SET status = 'SENT', provider_message_id = ?, last_error = NULL,
                      sent_at = ?, updated_at = ?
                WHERE id = ?""",
            (provider_message_id, _now(), _now(), message_id),
        )
    return get_message(conn, message_id)


def mark_failed(
    conn,
    message_id: int,
    error: str,
    *,
    next_attempt_at: str | None = None,
) -> dict:
    message = get_message(conn, message_id)
    if message["status"] != "SENDING":
        raise Invalid(f"cannot mark a {message['status']} message as failed")
    attempts = int(message["attempts"]) + 1
    status = "FAILED" if attempts >= int(message["max_attempts"]) else "PENDING"
    with conn:
        conn.execute(
            """UPDATE outbox
                  SET status = ?, attempts = ?, last_error = ?,
                      next_attempt_at = ?, updated_at = ?
                WHERE id = ?""",
            (
                status,
                attempts,
                str(error)[:1000],
                next_attempt_at,
                _now(),
                message_id,
            ),
        )
    return get_message(conn, message_id)


def defer_for_rate_limit(
    conn,
    message_id: int,
    error: str,
    *,
    retry_at: str,
    penalize: bool,
) -> dict:
    """Park a rate-limited message without spending normal delivery attempts.

    Local pacing (`penalize=False`) never counts against the message. A real
    Telegram punishment increments `rate_limit_hits`; after
    `QUEUE_RATE_LIMIT_MAX_HITS` real hits the message is marked FAILED so the
    operator can see it instead of retrying forever.
    """
    message = get_message(conn, message_id)
    if message["status"] != "SENDING":
        raise Invalid(f"cannot defer a {message['status']} message")
    hits = int(message.get("rate_limit_hits") or 0) + (1 if penalize else 0)
    status = (
        "FAILED"
        if penalize and hits >= config.QUEUE_RATE_LIMIT_MAX_HITS
        else "PENDING"
    )
    with conn:
        conn.execute(
            """UPDATE outbox
                  SET status = ?, rate_limit_hits = ?, last_error = ?,
                      next_attempt_at = ?, updated_at = ?
                WHERE id = ?""",
            (
                status,
                hits,
                str(error)[:1000],
                retry_at,
                _now(),
                message_id,
            ),
        )
    if status == "FAILED":
        from cuadra.agent import alerts

        alerts.record(
            conn,
            "outbox_failed",
            f"Outbox message {message_id} exhausted its rate-limit budget",
            severity="critical",
            entity="outbox",
            entity_id=message_id,
            details={
                "conversation_id": message.get("conversation_id"),
                "rate_limit_hits": hits,
                "max_hits": config.QUEUE_RATE_LIMIT_MAX_HITS,
                "error": str(error)[:500],
            },
            dedupe_key=f"outbox:{message_id}:failed",
        )
    return get_message(conn, message_id)


def cancel(conn, message_id: int, reason: str | None = None) -> dict:
    """Cancel a message that was not sent yet; sent messages stay untouched."""
    message = get_message(conn, message_id)
    if message["status"] in ("PENDING", "SENDING"):
        with conn:
            conn.execute(
                """UPDATE outbox
                      SET status = 'CANCELLED', last_error = ?, updated_at = ?
                    WHERE id = ?""",
                (str(reason or "cancelled")[:1000], _now(), message_id),
            )
    return get_message(conn, message_id)
