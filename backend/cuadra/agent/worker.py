"""Outbox delivery worker for v2.

The sender is injected so the unit stays testable and transport-agnostic. The
Telegram sender resolves the stored customer channel; pacing and flood handling
remain in the channel adapter/rate-limit layer.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from cuadra import channels, config
from cuadra.agent import outbox
from cuadra.ai import queue
from cuadra.channels import rate_limit
from cuadra.channels.telegram_user import _USERBOT_SENDER
from cuadra.domain import conversations

log = logging.getLogger("cuadra.worker")


class DeliveryCancelled(Exception):
    """The conversation was closed after the message was queued."""


def _retry_at(next_attempts: int) -> str:
    delay = min(
        config.QUEUE_BACKOFF_MAX_S,
        config.QUEUE_BACKOFF_BASE_S * (2 ** max(0, next_attempts - 1)),
    )
    return (datetime.now(timezone.utc) + timedelta(seconds=delay)).strftime(
        "%Y-%m-%d %H:%M:%S"
    )


def _rate_limit_at(exc: queue.RateLimited) -> str:
    """Absolute UTC timestamp for the outbox's next attempt."""
    retry_at = exc.retry_at
    if retry_at is None:
        wait = min(exc.retry_after, config.QUEUE_RATE_LIMIT_MAX_WAIT_S)
        retry_at = datetime.now(timezone.utc) + timedelta(seconds=wait)
    elif retry_at.tzinfo is None:
        retry_at = retry_at.replace(tzinfo=timezone.utc)
    else:
        retry_at = retry_at.astimezone(timezone.utc)
    return retry_at.strftime("%Y-%m-%d %H:%M:%S")


async def _pace_send(target: str) -> None:
    """Apply the same token bucket and per-chat floor as v1 before sending.

    Local pacing raises ``RateLimited(penalize=False)`` so the outbox parks the
    message without spending attempts. It never sleeps the delivery loop.
    """
    wait = await rate_limit.consume_token(_USERBOT_SENDER, 1.0)
    if wait > 0:
        retry_at = datetime.now(timezone.utc) + timedelta(seconds=wait)
        raise queue.RateLimited(
            wait,
            f"token bucket: wait {wait:.2f}s",
            account=False,
            penalize=False,
            retry_at=retry_at,
        )
    cwait = rate_limit.chat_floor_remaining(target)
    if cwait > 0:
        retry_at = datetime.now(timezone.utc) + timedelta(seconds=cwait)
        raise queue.RateLimited(
            cwait,
            f"per-chat floor: wait {cwait:.2f}s",
            account=False,
            penalize=False,
            retry_at=retry_at,
        )
    rate_limit.mark_chat_action(target)


async def deliver_next(
    conn,
    *,
    send,
    now: str | None = None,
    stale_after_s: int = 300,
):
    """Claim one due message, deliver it and persist the outcome."""
    message = outbox.claim_next(conn, now=now, stale_after_s=stale_after_s)
    if message is None:
        return None
    try:
        provider_message_id = await send(message)
    except queue.RateLimited as exc:
        return outbox.defer_for_rate_limit(
            conn,
            int(message["id"]),
            str(exc),
            retry_at=_rate_limit_at(exc),
            penalize=exc.penalize,
        )
    except DeliveryCancelled as exc:
        return outbox.cancel(conn, int(message["id"]), str(exc))
    except Exception as exc:  # noqa: BLE001 - one message must not stop the loop
        return outbox.mark_failed(
            conn,
            int(message["id"]),
            f"{type(exc).__name__}: {exc}",
            next_attempt_at=_retry_at(int(message["attempts"]) + 1),
        )
    return outbox.mark_sent(
        conn, int(message["id"]), provider_message_id=provider_message_id
    )


async def deliver_due(
    conn,
    *,
    send,
    limit: int = 20,
    now: str | None = None,
):
    """Deliver due messages until the queue is empty or the limit is reached."""
    delivered = []
    for _ in range(max(1, int(limit))):
        result = await deliver_next(conn, send=send, now=now)
        if result is None:
            break
        delivered.append(result)
    return delivered


async def run_forever(
    conn_factory,
    *,
    send_factory,
    interval_s: float = 1.0,
    limit: int = 20,
):
    """Poll the outbox forever; a delivery failure never kills the worker."""
    while True:
        conn = None
        try:
            conn = conn_factory()
            await deliver_due(conn, send=send_factory(conn), limit=limit)
        except Exception:  # noqa: BLE001 - transport/database hiccup
            log.exception("outbox worker iteration failed")
        finally:
            if conn is not None:
                conn.close()
        await asyncio.sleep(max(0.0, float(interval_s)))


def telegram_sender(conn):
    """Resolve the customer target and deliver text through the Telegram adapter."""

    async def send(message: dict) -> str | None:
        if message.get("kind") != "text":
            raise ValueError(f"unsupported outbox kind: {message.get('kind')}")
        conversation_id = message.get("conversation_id")
        if conversation_id is None:
            raise ValueError("outbox message has no conversation")
        conversation = conversations.get_conversation(conn, int(conversation_id))
        if conversation.get("status") == "CLOSED":
            raise DeliveryCancelled(
                f"conversation {conversation_id} is closed"
            )
        target = conversations.get_channel_identifier(
            conn, int(conversation["customer_id"]), str(message["channel"])
        )
        if not target:
            raise ValueError(
                f"no {message['channel']} identifier for conversation {conversation_id}"
            )
        adapter = channels.get_adapter(
            str(message["channel"]), conversation.get("identity")
        )
        if adapter is None:
            raise ValueError(f"no adapter for channel {message['channel']!r}")
        text = str((message.get("payload") or {}).get("text") or "").strip()
        if not text:
            raise ValueError("outbox text is empty")
        await _pace_send(target)
        return await adapter.send_text(target, text)

    return send
