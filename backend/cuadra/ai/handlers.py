"""Job handlers registered on the persistent queue."""

import asyncio
import json
import logging
import random
from datetime import datetime, timedelta, timezone

from cuadra import channels, config, db
from cuadra.agent import flags as agent_flags
from cuadra.agent import inbound as agent_inbound
from cuadra.channels import rate_limit
from cuadra.channels.telegram_user import _USERBOT_SENDER
from cuadra.channels import telegram_user
from cuadra.ai import tracing
from cuadra.ai import (
    assembler,
    memory,
    pipeline,
    prompts,
    queue,
    retrieval,
    stt,
    tcp_extractor,
    tcp_triage,
)
from cuadra.domain import (
    broadcasts as broadcasts_domain,
    catalog,
    catalog_mutations,
    conversations,
    escalations,
    events,
    sales as sales_domain,
    settings as settings_domain,
    turns,
)

log = logging.getLogger("cuadra.handlers")


def register() -> None:
    queue.register_handler("process_turn", process_turn)
    queue.register_handler("generate_reply", generate_reply)
    queue.register_handler("transcribe_audio", transcribe_audio)
    queue.register_handler("send_message", send_message)
    queue.register_handler("send_escalation", send_escalation)
    queue.register_handler("ask_tcp_reference", ask_tcp_reference)
    queue.register_handler("tcp_process", tcp_process)
    # Jobs queued by older versions/restarts keep working after the refactor.
    queue.register_handler("tcp_reply", tcp_process)
    queue.register_handler("dispatch_sale", dispatch_sale)
    queue.register_handler("notify_tcp_cancel", notify_tcp_cancel)
    queue.register_handler("notify_sale_cancelled", notify_sale_cancelled)
    queue.register_handler("sale_followup", sale_followup)
    queue.register_handler("resolve_supplier_peer", resolve_supplier_peer)
    queue.register_handler("send_broadcast", send_broadcast)
    queue.register_handler("reindex_product", reindex_product)
    queue.register_handler("reindex_all_products", reindex_all_products)


async def _check_token_bucket(sender) -> None:
    """Check the account-wide token bucket before a userbot send.

    Defers (RateLimited, penalize=False) when the bucket is empty, so the
    queue parks the job instead of sleeping the worker.
    """
    if sender is not telegram_user:
        return
    wait = await rate_limit.consume_token(_USERBOT_SENDER, 1.0)
    if wait > 0:
        tracing.trace_call(
            "handlers._check_token_bucket",
            {"sender": _USERBOT_SENDER, "wait_s": wait},
            {"action": "rate_limited", "reason": "token_bucket_empty"},
            ok=False,
            error=f"token bucket empty: wait {wait:.2f}s",
            error_type="RateLimited",
        )
        retry_at = datetime.now(timezone.utc) + timedelta(seconds=wait)
        raise queue.RateLimited(
            wait,
            f"token bucket: wait {wait:.2f}s",
            account=False,
            penalize=False,
            retry_at=retry_at,
        )


async def send_message(payload: dict) -> None:
    """Deliver a stored OUTBOUND message through its channel.

    Idempotent: a `message_sent` event marks delivery, so a requeued job
    (crash between send and completion) never double-sends.
    """
    conversation_id = payload["conversation_id"]
    message_id = payload["message_id"]

    conn = db.connect()
    try:
        sent = conn.execute(
            """SELECT 1 FROM events
               WHERE type = 'message_sent' AND entity = 'messages' AND entity_id = ?""",
            (message_id,),
        ).fetchone()
        if sent is not None:
            log.debug("message %s already sent, skipping", message_id)
            return
        message = conversations.get_message(conn, message_id)
        conversation = conversations.get_conversation(conn, conversation_id)
        target = conversations.get_channel_identifier(
            conn, conversation["customer_id"], conversation["channel"]
        )
    finally:
        conn.close()

    if target is None:
        log.warning("no channel identifier for conversation %s", conversation_id)
        return
    identity = conversation.get("identity") or "userbot"
    adapter = channels.get_adapter(conversation["channel"], identity)
    if adapter is None:
        log.warning(
            "no adapter for channel %r identity %r", conversation["channel"], identity
        )
        return

    delay = 0.0
    await _pace_send(adapter, target)

    if message["type"] == "image" and message["file_path"]:
        await adapter.send_image(
            target, str(config.DATA_DIR / message["file_path"]), caption=message["body"]
        )
        provider_message_id = None
    elif message["type"] == "audio" and message["file_path"]:
        await adapter.send_audio(target, str(config.DATA_DIR / message["file_path"]))
        provider_message_id = None
    else:
        provider_message_id = await adapter.send_text(target, message["body"] or "")

    conn = db.connect()
    try:
        events.log(
            conn,
            "bot",
            "message_sent",
            entity="messages",
            entity_id=message_id,
            details={
                "channel": conversation["channel"],
                "identity": identity,
                "delay_s": delay,
                "provider_message_id": provider_message_id,
            },
        )
    finally:
        conn.close()


def _pending_audio(conn, turn: dict) -> list[dict]:
    """Audio messages in this turn that still have no transcription."""
    ids = turns.message_ids(turn)
    if not ids:
        return []
    placeholders = ", ".join("?" for _ in ids)
    rows = conn.execute(
        f"""SELECT * FROM messages
            WHERE id IN ({placeholders}) AND type = 'audio'
              AND (body IS NULL OR TRIM(body) = '')
            ORDER BY id""",
        tuple(ids),
    ).fetchall()
    return [dict(row) for row in rows]


def _transcription_pending(conn, message_id: int) -> bool:
    row = conn.execute(
        """SELECT 1 FROM jobs
           WHERE type = 'transcribe_audio'
             AND status IN ('PENDING', 'IN_PROGRESS')
             AND json_extract(payload_json, '$.message_id') = ?
           LIMIT 1""",
        (message_id,),
    ).fetchone()
    return row is not None


def _queued_reply(conn, turn_id: int) -> int | None:
    """The outbound message already generated for this turn, if any.

    The `reply_queued` event is written right after the outbound message is
    stored, before the send job exists. It closes the crash window between
    "reply stored" and "reply queued" without ever generating a second reply.
    """
    row = conn.execute(
        """SELECT details_json FROM events
           WHERE type = 'reply_queued' AND entity = 'turns' AND entity_id = ?
           ORDER BY id DESC LIMIT 1""",
        (turn_id,),
    ).fetchone()
    if row is None:
        return None
    try:
        message_id = (json.loads(row["details_json"] or "{}")).get("message_id")
    except (TypeError, ValueError):
        return None
    return int(message_id) if message_id else None


def _ensure_send_job(conn, conversation_id: int, message_id: int) -> bool:
    """Recover a stored reply whose send job was lost in a crash."""
    sent = conn.execute(
        """SELECT 1 FROM events
           WHERE type = 'message_sent' AND entity = 'messages' AND entity_id = ?""",
        (message_id,),
    ).fetchone()
    if sent is not None:
        return False
    pending = conn.execute(
        """SELECT 1 FROM jobs
           WHERE type = 'send_message' AND status != 'FAILED'
             AND json_extract(payload_json, '$.message_id') = ?
           LIMIT 1""",
        (message_id,),
    ).fetchone()
    if pending is not None:
        return False
    queue.enqueue(
        "send_message",
        {"conversation_id": conversation_id, "message_id": message_id},
        priority=config.PRIORITY_CUSTOMER,
    )
    return True


async def process_turn(payload: dict) -> None:
    """Process one persisted turn: exactly one reply per customer burst.

    Idempotent by construction: the turn is claimed atomically and a job that
    wakes after the turn is DONE is a no-op. If the debounce deadline moved,
    the job is re-armed instead of answering halfway through the burst.
    """
    turn_id = payload["turn_id"]
    conn = db.connect()
    escalation_id = None
    try:
        turn = turns.get(conn, turn_id)
        if turn["status"] == "CANCELLED":
            log.debug("turn %s is CANCELLED, skipping", turn_id)
            return

        existing_reply = _queued_reply(conn, turn_id)
        if existing_reply is not None:
            # A crash after storing the reply must not generate a second one;
            # it only needs the missing `send_message` job (or none at all).
            _ensure_send_job(conn, turn["conversation_id"], existing_reply)
            if turn["status"] != "DONE":
                turns.mark_done(conn, turn_id)
            log.debug("turn %s already replied, skipping", turn_id)
            return
        if turn["status"] == "DONE":
            log.debug("turn %s is DONE, skipping", turn_id)
            return

        if turns.parse_ts(turn["due_at"]) > turns.now():
            # Woke too early (a new message re-armed the turn). An
            # IN_PROGRESS job cannot reschedule itself, so force a follow-up.
            assembler.schedule_turn(
                conn, turn_id, available_at=turn["due_at"], force=True
            )
            return

        pending_audio = _pending_audio(conn, turn)
        if pending_audio:
            for message in pending_audio:
                if _transcription_pending(conn, message["id"]):
                    continue
                queue.enqueue(
                    "transcribe_audio",
                    {
                        "conversation_id": turn["conversation_id"],
                        "message_id": message["id"],
                        "turn_id": turn_id,
                    },
                    priority=config.PRIORITY_CUSTOMER,
                )
            return

        if not turns.claim(conn, turn_id):
            log.debug("turn %s already claimed, skipping", turn_id)
            return

        # A message can join the turn between the deadline check above and the
        # claim. Every inbound re-arms `due_at` into the future, so re-reading
        # it now catches that race; anything later lands in a new turn.
        claimed = turns.get(conn, turn_id)
        if turns.parse_ts(claimed["due_at"]) > turns.now():
            turns.release(conn, turn_id)
            assembler.schedule_turn(
                conn, turn_id, available_at=claimed["due_at"], force=True
            )
            return
        turn = claimed

        # `claim` only moves OPEN -> PROCESSING and a manual close only cancels
        # OPEN turns, so this should never fire. It is free (the row is already
        # re-read) and keeps a future close policy from leaking a reply.
        if turn["status"] == "CANCELLED":
            log.debug("turn %s was cancelled while claiming, skipping", turn_id)
            return

        conversation = conversations.get_conversation(conn, turn["conversation_id"])
        if agent_flags.engine_for(conn, conversation) == "v2":
            await agent_inbound.handle_turn(conn, conversation, turn)
            return
        result = await pipeline.handle_turn(conn, conversation, turn)

        # --- latency breakdown ---
        # debounce: how long the turn waited for silence before processing
        due_at = turns.parse_ts(turn["due_at"])
        created_at = turns.parse_ts(turn["created_at"])
        debounce_ms = int((due_at - created_at).total_seconds() * 1000) if due_at and created_at else 0
        # queue: how long the job waited between creation and claim
        queue_ms = 0
        job_id = turn.get("job_id")
        if job_id is not None:
            job_row = conn.execute(
                "SELECT created_at, updated_at FROM jobs WHERE id = ?",
                (job_id,),
            ).fetchone()
            if job_row:
                j_created = turns.parse_ts(job_row["created_at"])
                j_updated = turns.parse_ts(job_row["updated_at"])
                if j_created and j_updated:
                    queue_ms = int((j_updated - j_created).total_seconds() * 1000)

        outbound = conversations.add_message(
            conn,
            turn["conversation_id"],
            "OUTBOUND",
            "bot",
            body=result["reply"],
            latency_ms=result["latency_ms"],
            # One outbound message per turn, even after a crash/retry.
            external_id=f"turn:{turn_id}",
        )
        turns.set_reply_message(conn, turn_id, outbound["id"])
        events.log(
            conn,
            "bot",
            "reply_generated",
            entity="conversations",
            entity_id=turn["conversation_id"],
            details={
                "turn_id": turn_id,
                "message_id": result["message_id"],
                "intent": result["intent"]["intencion"],
                "confidence": result["intent"]["confianza"],
                "product_id": result["product_id"],
                "escalate": result["escalate"],
                "generator": result["generator"],
                "degraded": result["degraded"],
                "latency_ms": result["latency_ms"],
                "intent_ms": result.get("intent_ms", 0),
                "compose_ms": result.get("compose_ms", 0),
                "debounce_ms": debounce_ms,
                "queue_ms": queue_ms,
                "context_tokens": result["context_tokens"],
                "stage": result.get("stage"),
                "sale_id": result.get("sale_id"),
                "sale_status": result.get("sale_status"),
            },
        )
        events.log(
            conn,
            "bot",
            "reply_queued",
            entity="turns",
            entity_id=turn_id,
            details={
                "message_id": outbound["id"],
                "conversation_id": turn["conversation_id"],
            },
        )
        if result["escalate"] and result["product_id"] and result["supplier_id"]:
            escalation, created = escalations.create(
                conn,
                conversation_id=turn["conversation_id"],
                product_id=result["product_id"],
                supplier_id=result["supplier_id"],
                question=result["escalation_question"] or result["reply"],
            )
            conversations.set_status(conn, turn["conversation_id"], "WAITING_TCP")
            events.log(
                conn,
                "bot",
                "escalation_created" if created else "escalation_reused",
                entity="escalations",
                entity_id=escalation["id"],
                details={
                    "product_id": result["product_id"],
                    "supplier_id": result["supplier_id"],
                },
            )
            # F4 (prueba #3): una fila reutilizada ya tiene su `send_escalation`
            # encolado; reencolarlo pediría la misma consulta dos veces.
            if created:
                escalation_id = escalation["id"]
        turns.mark_done(conn, turn_id)
        try:
            # After mark_done: the current turn is no longer PROCESSING, so the
            # summary can safely advance over older messages.
            await memory.maybe_summarize(conn, conversation)
        except Exception:  # noqa: BLE001 - summarising must never block delivery
            log.exception("summary failed for conversation %s", turn["conversation_id"])
    except Exception:
        # Never leave the turn stuck in PROCESSING: a queue retry must be able
        # to claim it again. A crash is recovered by turns.recover_open().
        try:
            turns.release(conn, turn_id)
        except Exception:  # noqa: BLE001 - bookkeeping must not mask the error
            log.exception("could not release turn %s", turn_id)
        raise
    finally:
        conn.close()

    if escalation_id is not None:
        queue.enqueue(
            "send_escalation",
            {"escalation_id": escalation_id},
            priority=config.PRIORITY_TCP,
        )
    queue.enqueue(
        "send_message",
        {"conversation_id": turn["conversation_id"], "message_id": outbound["id"]},
        priority=config.PRIORITY_CUSTOMER,
    )
    if result.get("sale_status") == "PENDING_DISPATCH" and result.get("sale_id"):
        queue.enqueue(
            "dispatch_sale",
            {"sale_id": result["sale_id"]},
            priority=config.PRIORITY_TCP,
        )


async def generate_reply(payload: dict) -> None:
    """Inbound message (text or transcribed audio) -> reply stored + queued to send."""
    conversation_id = payload["conversation_id"]
    message_id = payload["message_id"]
    conn = db.connect()
    escalation_id = None
    try:
        conversation = conversations.get_conversation(conn, conversation_id)
        inbound = conversations.get_message(conn, message_id)
        result = await pipeline.handle_incoming(conn, conversation, inbound)
        outbound = conversations.add_message(
            conn,
            conversation_id,
            "OUTBOUND",
            "bot",
            body=result["reply"],
            latency_ms=result["latency_ms"],
        )
        events.log(
            conn,
            "bot",
            "reply_generated",
            entity="conversations",
            entity_id=conversation_id,
            details={
                "message_id": message_id,
                "intent": result["intent"]["intencion"],
                "confidence": result["intent"]["confianza"],
                "product_id": result["product_id"],
                "escalate": result["escalate"],
                "generator": result["generator"],
                "degraded": result["degraded"],
                "latency_ms": result["latency_ms"],
                "context_tokens": result["context_tokens"],
                "stage": result.get("stage"),
                "sale_id": result.get("sale_id"),
                "sale_status": result.get("sale_status"),
            },
        )
        if result["escalate"] and result["product_id"] and result["supplier_id"]:
            escalation, created = escalations.create(
                conn,
                conversation_id=conversation_id,
                product_id=result["product_id"],
                supplier_id=result["supplier_id"],
                question=result["escalation_question"] or result["reply"],
            )
            conversations.set_status(conn, conversation_id, "WAITING_TCP")
            events.log(
                conn,
                "bot",
                "escalation_created" if created else "escalation_reused",
                entity="escalations",
                entity_id=escalation["id"],
                details={"product_id": result["product_id"], "supplier_id": result["supplier_id"]},
            )
            if created:
                escalation_id = escalation["id"]
        try:
            await memory.maybe_summarize(conn, conversation)
        except Exception:  # noqa: BLE001 - summarising must never block delivery
            log.exception("summary failed for conversation %s", conversation_id)
    finally:
        conn.close()
    if escalation_id is not None:
        queue.enqueue(
            "send_escalation",
            {"escalation_id": escalation_id},
            priority=config.PRIORITY_TCP,
        )
    queue.enqueue(
        "send_message",
        {"conversation_id": conversation_id, "message_id": outbound["id"]},
        priority=config.PRIORITY_CUSTOMER,
    )
    if result.get("sale_status") == "PENDING_DISPATCH" and result.get("sale_id"):
        queue.enqueue(
            "dispatch_sale",
            {"sale_id": result["sale_id"]},
            priority=config.PRIORITY_TCP,
        )


async def transcribe_audio(payload: dict) -> None:
    """Audio inbound -> transcription stored on the message -> reply job."""
    conversation_id = payload["conversation_id"]
    message_id = payload["message_id"]
    conn = db.connect()
    try:
        message = conversations.get_message(conn, message_id)
        if (message["body"] or "").strip():
            # A retry after the transcription was stored must not run STT again.
            log.debug("message %s already transcribed, skipping", message_id)
        else:
            abs_path = config.DATA_DIR / message["file_path"]
            initial_prompt = stt.build_initial_prompt(conn)
            result = await stt.transcribe(abs_path, initial_prompt=initial_prompt)
            conversations.set_message_body(conn, message_id, result["text"])
            events.log(
                conn,
                "stt",
                "audio_transcribed",
                entity="messages",
                entity_id=message_id,
                details=result,
            )
    finally:
        conn.close()

    next_job = payload.get("next_job")
    if next_job == "tcp_process":
        # TCP audio used to be queued as tcp_reply, which reads `body` before
        # transcription existed. Requeue the real triage job instead.
        supplier_id = payload.get("supplier_id")
        if supplier_id is None:
            raise queue.PermanentJobError("tcp_process job has no supplier_id")
        queue.enqueue(
            "tcp_process",
            {
                "conversation_id": conversation_id,
                "message_id": message_id,
                "supplier_id": supplier_id,
            },
            priority=config.PRIORITY_TCP,
        )
        return

    turn_id = payload.get("turn_id")
    if turn_id is not None:
        # Re-arm the same turn; process_turn answers once all audio is ready.
        conn = db.connect()
        try:
            try:
                turn = turns.get(conn, turn_id)
            except LookupError:
                turn = None
            if turn is not None and turn["status"] not in ("DONE", "CANCELLED"):
                assembler.schedule_turn(conn, turn_id, available_at=turns.iso())
        finally:
            conn.close()
        return

    queue.enqueue(
        "generate_reply",
        {"conversation_id": conversation_id, "message_id": message_id},
        priority=config.PRIORITY_CUSTOMER,
    )


def _human_delay() -> float:
    """Seconds to wait before sending (always 0: no cosmetic delay)."""
    return 0.0


async def _pace_send(adapter, target: str) -> None:
    """Pace a send: account-wide token bucket + per-chat floor.

    No cosmetic sleeps. If the bucket is empty or the chat floor is active,
    raises ``RateLimited(penalize=False)`` so the queue parks the job and
    retries later instead of sleeping the worker.
    """
    await _check_token_bucket(adapter)

    cwait = rate_limit.chat_floor_remaining(target)
    if cwait > 0:
        tracing.trace_call(
            "handlers._pace_send",
            {"target": target, "chat_floor_wait_s": cwait},
            {"action": "rate_limited", "reason": "chat_floor_active"},
            ok=False,
            error=f"chat floor active: wait {cwait:.2f}s",
            error_type="RateLimited",
        )
        retry_at = datetime.now(timezone.utc) + timedelta(seconds=cwait)
        raise queue.RateLimited(
            cwait,
            f"per-chat floor: wait {cwait:.2f}s",
            account=False,
            penalize=False,
            retry_at=retry_at,
        )

    from cuadra.channels import telegram_user

    if adapter is telegram_user:
        rate_limit.mark_chat_action(target)


async def send_message(payload: dict) -> None:
    """Deliver a stored OUTBOUND message through its channel, human-like.

    Idempotent: a `message_sent` event marks delivery, so a requeued job
    (crash between send and completion) never double-sends.
    """
    conversation_id = payload["conversation_id"]
    message_id = payload["message_id"]

    tracing.trace_call(
        "handlers.send_message",
        {
            "conversation_id": conversation_id,
            "message_id": message_id,
        },
        None,
        ok=True,
    )

    conn = db.connect()
    try:
        sent = conn.execute(
            """SELECT 1 FROM events
               WHERE type = 'message_sent' AND entity = 'messages' AND entity_id = ?""",
            (message_id,),
        ).fetchone()
        if sent is not None:
            log.debug("message %s already sent, skipping", message_id)
            return
        message = conversations.get_message(conn, message_id)
        conversation = conversations.get_conversation(conn, conversation_id)
        if conversation["status"] == "CLOSED":
            log.debug(
                "conversation %s is closed, skipping message %s",
                conversation_id,
                message_id,
            )
            return
        target = conversations.get_channel_identifier(
            conn, conversation["customer_id"], conversation["channel"]
        )
    finally:
        conn.close()

    if target is None:
        log.warning("no channel identifier for conversation %s", conversation_id)
        return
    identity = conversation.get("identity") or "userbot"
    adapter = channels.get_adapter(conversation["channel"], identity)
    if adapter is None:
        log.warning(
            "no adapter for channel %r identity %r", conversation["channel"], identity
        )
        return

    delay = 0.0
    await _pace_send(adapter, target)

    if message["type"] == "image" and message["file_path"]:
        await adapter.send_image(
            target, str(config.DATA_DIR / message["file_path"]), caption=message["body"]
        )
        provider_message_id = None
    elif message["type"] == "audio" and message["file_path"]:
        await adapter.send_audio(target, str(config.DATA_DIR / message["file_path"]))
        provider_message_id = None
    else:
        provider_message_id = await adapter.send_text(target, message["body"] or "")

    conn = db.connect()
    try:
        events.log(
            conn,
            "bot",
            "message_sent",
            entity="messages",
            entity_id=message_id,
            details={
                "channel": conversation["channel"],
                "identity": identity,
                "delay_s": delay,
                "provider_message_id": provider_message_id,
            },
        )
    finally:
        conn.close()
    tracing.trace_call(
        "handlers.send_message",
        {
            "conversation_id": conversation_id,
            "message_id": message_id,
            "target": target,
            "message_type": message["type"],
        },
        {
            "provider_message_id": provider_message_id,
            "sent": True,
        },
        ok=True,
        conversation_id=conversation_id,
    )


async def send_escalation(payload: dict) -> None:
    """Write the TCP the client's question, with a human delay (Hito 5).

    Idempotent via `escalation_sent` event: a requeued job never double-asks.
    """
    escalation_id = payload["escalation_id"]
    conn = db.connect()
    try:
        escalation = escalations.get(conn, escalation_id)
        if escalation["status"] != "PENDING":
            log.debug("escalation %s not pending, skipping", escalation_id)
            return
        already = conn.execute(
            """SELECT 1 FROM events
               WHERE type = 'escalation_sent' AND entity = 'escalations' AND entity_id = ?""",
            (escalation_id,),
        ).fetchone()
        if already is not None:
            log.debug("escalation %s already sent, skipping", escalation_id)
            return
        supplier = catalog.get_supplier(conn, escalation["supplier_id"])
        conversation = conversations.get_conversation(conn, escalation["conversation_id"])
        identity = _tcp_identity(conversation.get("identity"))
        product = None
        if escalation["product_id"]:
            try:
                product = catalog.get_product(conn, escalation["product_id"])
            except catalog.NotFound:
                product = None
        target = supplier.get("telegram_peer_id") or supplier.get("telegram_id")
    finally:
        conn.close()

    if not target:
        log.warning("supplier %s has no telegram_id; cannot escalate", escalation["supplier_id"])
        return
    adapter = channels.get_adapter("telegram", identity)
    if adapter is None:
        return

    if identity == "userbot" and not supplier.get("telegram_peer_id"):
        from cuadra.channels import telegram_user

        try:
            peer_id = await telegram_user.resolve_peer(target)
        except Exception:  # noqa: BLE001 - sending may still resolve the handle
            log.warning(
                "could not resolve supplier %s peer", escalation["supplier_id"], exc_info=True
            )
            peer_id = None
        if peer_id:
            target = peer_id
            supplier["telegram_peer_id"] = peer_id
            conn = db.connect()
            try:
                catalog.set_supplier_telegram_peer(
                    conn, escalation["supplier_id"], peer_id
                )
                events.log(
                    conn,
                    "bot",
                    "supplier_peer_resolved",
                    entity="suppliers",
                    entity_id=escalation["supplier_id"],
                    details={"telegram_id": supplier.get("telegram_id"), "peer_id": peer_id},
                )
            finally:
                conn.close()

    text = prompts.TEMPLATES["escalation_question"].format(
        escalation_id=escalation_id,
        producto=(product["name"] if product else "un producto del catálogo"),
        pregunta=escalation["question"],
    )
    await _pace_send(adapter, target)
    await adapter.send_text(target, text)

    conn = db.connect()
    try:
        escalations.set_tcp_message_sent(conn, escalation_id, text)
        events.log(
            conn,
            "bot",
            "escalation_sent",
            entity="escalations",
            entity_id=escalation_id,
            details={
                "supplier_id": escalation["supplier_id"],
                "target": target,
                "identity": identity,
            },
        )
    finally:
        conn.close()


def _tcp_reference_asked(conn, message_id: int) -> bool:
    row = conn.execute(
        """SELECT 1 FROM events
           WHERE type = 'tcp_reference_asked' AND entity = 'messages'
             AND entity_id = ?
           LIMIT 1""",
        (message_id,),
    ).fetchone()
    return row is not None


def _ask_tcp_reference(
    *, supplier_id: int, conversation_id: int, message_id: int, kind: str
) -> None:
    """Queue one clarification to the TCP when a message cannot be matched.

    ID primero: si el TCP repite el mensaje citando `V-000001` o `[E-0003]`,
    la correlación es determinista. Se pide una sola vez por mensaje.
    """
    queue.enqueue(
        "ask_tcp_reference",
        {
            "supplier_id": supplier_id,
            "conversation_id": conversation_id,
            "message_id": message_id,
            "kind": kind,
        },
        priority=config.PRIORITY_TCP,
    )


async def ask_tcp_reference(payload: dict) -> None:
    """Ask the TCP to repeat an ack or an answer citing its reference."""
    supplier_id = payload["supplier_id"]
    conversation_id = payload["conversation_id"]
    message_id = payload["message_id"]
    kind = payload.get("kind") or "ack"

    conn = db.connect()
    try:
        if _tcp_reference_asked(conn, message_id):
            log.debug("reference already requested for message %s", message_id)
            return
        supplier = catalog.get_supplier(conn, supplier_id)
        conversation = conversations.get_conversation(conn, conversation_id)
        identity = _tcp_identity((conversation or {}).get("identity"))
        if kind == "escalation":
            placeholders = ", ".join("?" for _ in escalations.OPEN_STATUSES)
            row = conn.execute(
                f"""SELECT id FROM escalations
                    WHERE supplier_id = ? AND status IN ({placeholders})
                    ORDER BY id LIMIT 1""",
                (supplier_id, *escalations.OPEN_STATUSES),
            ).fetchone()
            ejemplo = int(row["id"]) if row is not None else 1
            template = "tcp_escalation_ambiguous"
        else:
            row = conn.execute(
                """SELECT order_code FROM sales
                   WHERE supplier_id = ? AND status IN ('DISPATCHED', 'CONFIRMED')
                   ORDER BY id LIMIT 1""",
                (supplier_id,),
            ).fetchone()
            ejemplo = row["order_code"] if row is not None else "V-000001"
            template = "tcp_ack_ambiguous"
        target = supplier.get("telegram_peer_id") or supplier.get("telegram_id")
    finally:
        conn.close()

    if not target:
        log.warning("supplier %s has no telegram target; cannot ask for a reference", supplier_id)
        return
    adapter = channels.get_adapter("telegram", identity)
    if adapter is None:
        return

    text = prompts.TEMPLATES[template].format(ejemplo=ejemplo)
    try:
        await _pace_send(adapter, target)
        await adapter.send_text(target, text)
    except queue.RateLimited:
        raise
    except Exception:  # noqa: BLE001 - a clarification must not break the queue
        log.warning("could not ask supplier %s for a reference", supplier_id, exc_info=True)
        return

    conn = db.connect()
    try:
        events.log(
            conn,
            "bot",
            "tcp_reference_asked",
            entity="messages",
            entity_id=message_id,
            details={"supplier_id": supplier_id, "kind": kind},
        )
    finally:
        conn.close()


def _tcp_identity(conversation_identity: str | None) -> str:
    """Pick the Telegram account used to talk to suppliers.

    TCPs are contacts of the operator userbot: the customer-facing bot can only
    message users who started it and rejects `@usuario` targets. The userbot is
    preferred whenever it is connected; the conversation identity keeps dummy or
    offline setups working.
    """
    from cuadra.channels import telegram_user

    if telegram_user.available():
        return "userbot"
    return conversation_identity or "userbot"


def _sale_product_name(sale: dict) -> str:
    try:
        context = json.loads(sale.get("context_json") or "{}")
    except (TypeError, ValueError):
        context = {}
    return context.get("product_name") or f"producto {sale['product_id']}"


async def dispatch_sale(payload: dict) -> None:
    """Send a PENDING_DISPATCH sale to its TCP (idempotent by sale status)."""
    sale_id = int(payload["sale_id"])
    conn = db.connect()
    try:
        sale = sales_domain.get_sale(conn, sale_id)
        if sale["status"] != "PENDING_DISPATCH":
            log.debug("sale %s is %s, not dispatching", sale_id, sale["status"])
            return
        supplier = catalog.get_supplier(conn, sale["supplier_id"])
        conversation = conversations.get_conversation(conn, sale["conversation_id"])
        identity = _tcp_identity(conversation.get("identity"))
        order_code = sale["order_code"]
        product_name = _sale_product_name(sale)
    finally:
        conn.close()

    target = supplier.get("telegram_peer_id") or supplier.get("telegram_id")
    if not target:
        conn = db.connect()
        try:
            sales_domain.mark_needs_operator(
                conn, sale_id, "supplier has no telegram_id for dispatch"
            )
        finally:
            conn.close()
        return

    adapter = channels.get_adapter("telegram", identity)
    if adapter is None:
        conn = db.connect()
        try:
            sales_domain.mark_needs_operator(
                conn, sale_id, "telegram bot adapter unavailable"
            )
        finally:
            conn.close()
        return

    # Telegram reports inbound messages with a numeric id; persist it once so the
    # supplier's RECIBIDO/ENTREGADO acks match this row without a lookup.
    if identity == "userbot" and not supplier.get("telegram_peer_id"):
        from cuadra.channels import telegram_user

        try:
            peer_id = await telegram_user.resolve_peer(target)
        except Exception:  # noqa: BLE001 - sending may still resolve the handle
            log.warning("could not resolve supplier %s peer", sale["supplier_id"], exc_info=True)
            peer_id = None
        if peer_id:
            target = peer_id
            supplier["telegram_peer_id"] = peer_id
            conn = db.connect()
            try:
                catalog.set_supplier_telegram_peer(conn, sale["supplier_id"], peer_id)
                events.log(
                    conn,
                    "bot",
                    "supplier_peer_resolved",
                    entity="suppliers",
                    entity_id=sale["supplier_id"],
                    details={"telegram_id": supplier.get("telegram_id"), "peer_id": peer_id},
                )
            finally:
                conn.close()

    text = prompts.TEMPLATES["tcp_order"].format(
        order_code=order_code,
        producto=product_name,
        product_id=sale["product_id"],
        cantidad=sale["quantity"],
        total=f"{float(sale['amount']):g}",
        moneda=sale["currency"],
        cliente=sale["recipient_name"],
        zona=sale["delivery_zone"],
        direccion=sale["delivery_address"],
        telefono=sale["customer_phone"],
    )
    try:
        await _pace_send(adapter, target)
        tcp_message_id = await adapter.send_text(target, text)
    except queue.RateLimited:
        # Pacing is not a dispatch failure: let the queue park the job and retry
        # instead of asking the operator to intervene (see notify_tcp_cancel).
        raise
    except Exception as exc:  # noqa: BLE001 - operator takes over on any send error
        log.exception("sale %s dispatch failed", sale_id)
        conn = db.connect()
        try:
            sales_domain.mark_needs_operator(
                conn, sale_id, f"dispatch failed: {str(exc)[:300]}"
            )
        finally:
            conn.close()
        return

    conn = db.connect()
    try:
        sales_domain.mark_dispatched(conn, sale_id, tcp_message_id)
    finally:
        conn.close()


def _tcp_cancel_notified(conn, sale_id: int) -> bool:
    row = conn.execute(
        """SELECT 1 FROM events
           WHERE type = 'tcp_cancel_notified' AND entity = 'sales' AND entity_id = ?
           LIMIT 1""",
        (sale_id,),
    ).fetchone()
    return row is not None


def _log_cancel_skip(sale_id: int, reason: str) -> None:
    conn = db.connect()
    try:
        events.log(
            conn,
            "bot",
            "tcp_cancel_skipped",
            entity="sales",
            entity_id=sale_id,
            details={"reason": reason},
        )
    finally:
        conn.close()


async def notify_tcp_cancel(payload: dict) -> None:
    """Tell the TCP that an order already in its chat was cancelled.

    Idempotent by the `tcp_cancel_notified` event, so a requeued job never
    sends the notice twice. Pacing (`RateLimited`) propagates to the queue,
    which parks the job without spending an attempt; a real send error is
    logged and left as an audit event instead of blocking the operator.
    """
    sale_id = int(payload["sale_id"])
    conn = db.connect()
    try:
        sale = sales_domain.get_sale(conn, sale_id)
        if sale["status"] != "CANCELLED":
            log.debug("sale %s is %s, not notifying cancellation", sale_id, sale["status"])
            return
        if _tcp_cancel_notified(conn, sale_id):
            log.debug("cancellation of sale %s already notified", sale_id)
            return
        supplier = catalog.get_supplier(conn, sale["supplier_id"])
        conversation = conversations.get_conversation(conn, sale["conversation_id"])
        identity = _tcp_identity((conversation or {}).get("identity"))
        product_name = _sale_product_name(sale)
    finally:
        conn.close()

    target = supplier.get("telegram_peer_id") or supplier.get("telegram_id")
    if not target:
        _log_cancel_skip(sale_id, "supplier has no telegram target")
        return
    adapter = channels.get_adapter("telegram", identity)
    if adapter is None:
        _log_cancel_skip(sale_id, "telegram bot adapter unavailable")
        return

    text = prompts.TEMPLATES["tcp_cancel"].format(
        order_code=sale["order_code"],
        producto=product_name,
        cantidad=sale["quantity"],
        motivo=sale["notes"] or "cancelada por el operador",
    )
    try:
        await _pace_send(adapter, target)
        await adapter.send_text(target, text)
    except queue.RateLimited:
        raise
    except Exception as exc:  # noqa: BLE001 - a notice must not break the queue
        log.warning("sale %s cancellation notice failed", sale_id, exc_info=True)
        conn = db.connect()
        try:
            events.log(
                conn,
                "bot",
                "tcp_cancel_failed",
                entity="sales",
                entity_id=sale_id,
                details={"error": str(exc)[:300]},
            )
        finally:
            conn.close()
        return

    conn = db.connect()
    try:
        events.log(
            conn,
            "bot",
            "tcp_cancel_notified",
            entity="sales",
            entity_id=sale_id,
            details={"order_code": sale["order_code"], "supplier_id": sale["supplier_id"]},
        )
    finally:
        conn.close()


async def notify_sale_cancelled(payload: dict) -> None:
    """Tell the customer that an operator-cancelled order was cancelled.

    Uses the regular outbound outbox (`send_message`) so the message keeps the
    same pacing, persistence and restart recovery as every other reply. A
    deterministic `external_id`, plus `_ensure_send_job`, makes a retried job
    neither duplicate the message nor lose its send job.
    """
    sale_id = int(payload["sale_id"])
    conn = db.connect()
    try:
        sale = sales_domain.get_sale(conn, sale_id)
        if sale["status"] != "CANCELLED" or not sale["conversation_id"]:
            log.debug("sale %s is not a cancelled sale with a conversation", sale_id)
            return
        text = prompts.TEMPLATES["sale_cancelled"].format(order_code=sale["order_code"])
        message, created = conversations.add_message_with_status(
            conn,
            sale["conversation_id"],
            "OUTBOUND",
            "bot",
            body=text,
            external_id=f"sale-cancelled-{sale_id}",
        )
        if created:
            events.log(
                conn,
                "bot",
                "sale_cancelled_notified",
                entity="sales",
                entity_id=sale_id,
                details={"order_code": sale["order_code"], "message_id": message["id"]},
            )
        _ensure_send_job(conn, sale["conversation_id"], message["id"])
    finally:
        conn.close()


_FOLLOWUP_TEMPLATE = {
    "CONFIRMED": "sale_followup_preparing",
    "NEEDS_OPERATOR": "sale_followup_optional",
}


async def sale_followup(payload: dict) -> None:
    """Send the one reminder a stuck sale owes its customer (doc 13 §10.24).

    The scheduler enqueues one job per candidate; this handler re-reads the sale
    so an approval, dispatch or cancellation that happened in between is a
    no-op. The deterministic `external_id` (plus `followup_sent_at`) makes a
    retry or a restart neither duplicate the message nor bring the sale back to
    the sweep.
    """
    sale_id = int(payload["sale_id"])
    trigger = payload.get("trigger") or "scheduler"
    conn = db.connect()
    try:
        sale = sales_domain.get_sale(conn, sale_id)
        if trigger == "scheduler" and settings_domain.sales_followup_mode(conn) != "on":
            # A job parked overnight must not send after the operator turns the
            # mode off; a manual click is an explicit decision and bypasses this.
            log.debug("sale %s follow-up mode is off: skipping", sale_id)
            return
        if sale["status"] not in sales_domain.FOLLOWUP_MESSAGE_STATUSES:
            log.debug("sale %s is %s: no customer follow-up", sale_id, sale["status"])
            return
        if sale.get("followup_muted_at") and trigger != "manual":
            log.debug("sale %s follow-up is muted", sale_id)
            return
        conversation_id = sale["conversation_id"]
        if not conversation_id:
            return
        conversation = conversations.get_conversation(conn, conversation_id)
        if conversation["status"] == "CLOSED":
            log.debug("conversation %s is closed: no follow-up", conversation_id)
            return
        key = _FOLLOWUP_TEMPLATE[sale["status"]]
        text = prompts.TEMPLATES[key].format(order_code=sale["order_code"])
        message, created = conversations.add_message_with_status(
            conn,
            conversation_id,
            "OUTBOUND",
            "bot",
            body=text,
            external_id=f"sale-followup-{sale_id}",
        )
        if created:
            events.log(
                conn,
                "bot",
                "sale_followup_sent",
                entity="sales",
                entity_id=sale_id,
                details={
                    "order_code": sale["order_code"],
                    "status": sale["status"],
                    "message_id": message["id"],
                    "trigger": trigger,
                },
            )
        if not sale.get("followup_sent_at"):
            sales_domain.mark_followup_sent(conn, sale_id)
        _ensure_send_job(conn, conversation_id, message["id"])
    finally:
        conn.close()


def recover_pending_dispatches() -> int:
    """Re-arm dispatch jobs for sales left PENDING_DISPATCH by a restart."""
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT id FROM sales WHERE status = 'PENDING_DISPATCH' ORDER BY id"
        ).fetchall()
        sale_ids = []
        for row in rows:
            pending = conn.execute(
                """SELECT 1 FROM jobs
                   WHERE type = 'dispatch_sale'
                     AND status IN ('PENDING', 'IN_PROGRESS')
                     AND json_extract(payload_json, '$.sale_id') = ?
                   LIMIT 1""",
                (int(row["id"]),),
            ).fetchone()
            if pending is None:
                sale_ids.append(int(row["id"]))
    finally:
        conn.close()
    for sale_id in sale_ids:
        queue.enqueue(
            "dispatch_sale", {"sale_id": sale_id}, priority=config.PRIORITY_TCP
        )
    return len(sale_ids)


_SALE_ACK_TEMPLATE = {
    "CONFIRMED": "sale_confirmed",
    "DELIVERED": "sale_delivered",
    "NEEDS_OPERATOR": "sale_unavailable",
}


def _notify_sale_ack(conversation_id: int, order_code: str, action: str) -> None:
    key = _SALE_ACK_TEMPLATE.get(action)
    if key is None:
        return
    text = prompts.TEMPLATES[key].format(order_code=order_code)
    conn = db.connect()
    try:
        outbound = conversations.add_message(
            conn, conversation_id, "OUTBOUND", "bot", body=text
        )
    finally:
        conn.close()
    queue.enqueue(
        "send_message",
        {"conversation_id": conversation_id, "message_id": outbound["id"]},
        priority=config.PRIORITY_CUSTOMER,
    )


def _tcp_already_processed(conn, message_id: int) -> bool:
    row = conn.execute(
        """SELECT 1 FROM events
           WHERE type = 'tcp_processed' AND entity = 'messages' AND entity_id = ?
           LIMIT 1""",
        (message_id,),
    ).fetchone()
    return row is not None


def _mark_tcp_processed(
    conn,
    *,
    message_id: int,
    supplier_id: int,
    kind: str,
    details: dict | None = None,
) -> None:
    events.log(
        conn,
        "bot",
        "tcp_processed",
        entity="messages",
        entity_id=message_id,
        details={"supplier_id": supplier_id, "kind": kind, **(details or {})},
    )


async def tcp_process(payload: dict) -> None:
    """Triage a supplier message: sale ack, escalation answer or catalog update.

    Absorbs the phase-3 `tcp_reply`: `[E-###]`/`[V-######]` are honoured,
    audio arrives already transcribed, and a retried job never applies twice.
    """
    conversation_id = payload["conversation_id"]
    message_id = payload["message_id"]
    supplier_id = payload["supplier_id"]

    conn = db.connect()
    sends: list[tuple[int, int]] = []
    try:
        if _tcp_already_processed(conn, message_id):
            log.debug("TCP message %s already processed, skipping", message_id)
            return

        message = conversations.get_message(conn, message_id)
        answer = (message["body"] or "").strip()
        if not answer:
            events.log(
                conn,
                "bot",
                "tcp_empty_message",
                entity="suppliers",
                entity_id=supplier_id,
                details={"message_id": message_id},
            )
            _mark_tcp_processed(
                conn, message_id=message_id, supplier_id=supplier_id, kind="EMPTY"
            )
            return

        escalation_ids, order_codes = tcp_triage.parse_case_ids(answer)
        # An explicit escalation reference always wins over sale-ack keywords.
        if not escalation_ids:
            sale, action = sales_domain.apply_tcp_ack(conn, supplier_id, answer)
            if sale is not None and action is not None:
                events.log(
                    conn,
                    "bot",
                    "tcp_sale_ack",
                    entity="sales",
                    entity_id=sale["id"],
                    details={
                        "action": action,
                        "order_code": sale["order_code"],
                        "message_id": message_id,
                        "order_codes": order_codes,
                    },
                )
                _mark_tcp_processed(
                    conn,
                    message_id=message_id,
                    supplier_id=supplier_id,
                    kind="SALE_ACK",
                    details={"action": action, "sale_id": sale["id"]},
                )
                # The customer must hear the outcome even though this job ends
                # here; `_notify_sale_ack` opens its own connection and queues
                # the `send_message` job.
                if sale["conversation_id"]:
                    _notify_sale_ack(
                        sale["conversation_id"], sale["order_code"], action
                    )
                return
            if action == "AMBIGUOUS":
                # Ack keyword present but more than one open sale and no order
                # code: flag it and ask the TCP for the reference. Never guess.
                events.log(
                    conn,
                    "bot",
                    "tcp_sale_ack_ambiguous",
                    entity="suppliers",
                    entity_id=supplier_id,
                    details={
                        "message_id": message_id,
                        "text": answer[:200],
                    },
                )
                _mark_tcp_processed(
                    conn,
                    message_id=message_id,
                    supplier_id=supplier_id,
                    kind="SALE_ACK_AMBIGUOUS",
                    details={"text": answer[:200]},
                )
                _ask_tcp_reference(
                    supplier_id=supplier_id,
                    conversation_id=conversation_id,
                    message_id=message_id,
                    kind="ack",
                )
                return
            if action == "DUPLICATE":
                # The ack repeats one already applied: no client message, no
                # second notification.
                events.log(
                    conn,
                    "bot",
                    "tcp_sale_ack_duplicate",
                    entity="suppliers",
                    entity_id=supplier_id,
                    details={"message_id": message_id, "text": answer[:200]},
                )
                _mark_tcp_processed(
                    conn,
                    message_id=message_id,
                    supplier_id=supplier_id,
                    kind="SALE_ACK_DUPLICATE",
                )
                return
            if sales_domain.detect_ack(answer) is not None:
                # An ack that matched no sale must never fall through to the
                # escalation correlation: "Entregado" is not an answer about a
                # product (prueba #3, 04:57-04:59).
                events.log(
                    conn,
                    "bot",
                    "tcp_ack_unmatched",
                    entity="suppliers",
                    entity_id=supplier_id,
                    details={
                        "message_id": message_id,
                        "text": answer[:200],
                        "kind": sales_domain.detect_ack(answer),
                    },
                )
                _mark_tcp_processed(
                    conn,
                    message_id=message_id,
                    supplier_id=supplier_id,
                    kind="ACK_UNMATCHED",
                    details={"text": answer[:200]},
                )
                return

        correlation = tcp_triage.correlate(conn, supplier_id=supplier_id, text=answer)
        if correlation.reason.startswith("case_not_"):
            events.log(
                conn,
                "bot",
                correlation.reason,
                entity="suppliers",
                entity_id=supplier_id,
                details={
                    "message_id": message_id,
                    "escalation_ids": escalation_ids,
                    "status": (correlation.escalation or {}).get("status"),
                },
            )
            _mark_tcp_processed(
                conn,
                message_id=message_id,
                supplier_id=supplier_id,
                kind=correlation.reason.upper(),
            )
            return
        if not correlation.found:
            events.log(
                conn,
                "bot",
                "tcp_reply_unmatched",
                entity="suppliers",
                entity_id=supplier_id,
                details={
                    "message_id": message_id,
                    "triage": tcp_triage.classify(answer),
                    "method": correlation.method,
                    "reason": correlation.reason,
                    "escalation_ids": escalation_ids,
                },
            )
            _mark_tcp_processed(
                conn,
                message_id=message_id,
                supplier_id=supplier_id,
                kind="UNMATCHED",
                details={"triage": tcp_triage.classify(answer)},
            )
            return

        escalation = correlation.escalation
        product_id = correlation.product_id
        if (
            escalation is not None
            and correlation.ambiguous
            and len(correlation.candidates) > 1
        ):
            # Varias consultas abiertas y ninguna referencia: no se resuelve
            # ninguna ni se le escribe a un cliente por una suposición. Se pide
            # la referencia al TCP (ID primero, igual que en los acks).
            events.log(
                conn,
                "bot",
                "tcp_reply_ambiguous",
                entity="suppliers",
                entity_id=supplier_id,
                details={
                    "message_id": message_id,
                    "text": answer[:200],
                    "reason": correlation.reason,
                    "candidates": [
                        int(item["id"]) for item in correlation.candidates
                    ],
                },
            )
            _mark_tcp_processed(
                conn,
                message_id=message_id,
                supplier_id=supplier_id,
                kind="REPLY_AMBIGUOUS",
                details={"reason": correlation.reason},
            )
            _ask_tcp_reference(
                supplier_id=supplier_id,
                conversation_id=conversation_id,
                message_id=message_id,
                kind="escalation",
            )
            return
        if product_id is None:
            events.log(
                conn,
                "bot",
                "tcp_reply_unmatched",
                entity="suppliers",
                entity_id=supplier_id,
                details={"message_id": message_id, "reason": "correlation_without_product"},
            )
            _mark_tcp_processed(
                conn, message_id=message_id, supplier_id=supplier_id, kind="UNMATCHED"
            )
            return

        product = catalog.get_product(conn, product_id)
        if not tcp_triage.looks_like_answer(answer):
            # Prueba #3 (F2): una queja del TCP no es un dato del producto ni
            # una respuesta para el cliente. No se guarda, no se reenvía y la
            # consulta sigue abierta esperando el dato real.
            events.log(
                conn,
                "bot",
                "tcp_not_an_answer",
                entity="suppliers",
                entity_id=supplier_id,
                details={"message_id": message_id, "text": answer[:200]},
            )
            if escalation is not None:
                events.log(
                    conn,
                    "bot",
                    "escalation_unconfirmed",
                    entity="escalations",
                    entity_id=int(escalation["id"]),
                    details={
                        "message_id": message_id,
                        "reason": "not_an_answer",
                    },
                )
            _mark_tcp_processed(
                conn,
                message_id=message_id,
                supplier_id=supplier_id,
                kind="NOT_AN_ANSWER",
                details={"text": answer[:200]},
            )
            return
        if escalation is not None and escalation["status"] in escalations.OPEN_STATUSES:
            escalations.set_answer(conn, escalation["id"], answer)

        extraction = await tcp_extractor.extract(
            product,
            answer,
            conversation_id=conversation_id,
            job_id=payload.get("job_id"),
        )

        # Compose the customer-facing reply once, from the original question and
        # the supplier's answer. `None` means the deterministic fallback stays.
        composed_reply = await tcp_triage.compose_customer_reply(
            product,
            question=escalation.get("question") if escalation else None,
            answer=answer,
            summary=extraction.customer_answer_summary if extraction else None,
            conversation_id=conversation_id,
        )

        mutation = None
        if extraction is not None and extraction.has_catalog_update:
            mutation = catalog_mutations.apply_tcp_update(
                conn,
                product_id=product_id,
                supplier_id=supplier_id,
                escalation_id=int(escalation["id"]) if escalation else None,
                source_message_id=message_id,
                source_text=answer,
                extraction=extraction,
                correlation_method=correlation.method,
                ambiguous=correlation.ambiguous,
            )

        if mutation is not None:
            if mutation["status"] == "APPLIED":
                sends = tcp_triage.resume_escalations(
                    conn,
                    product_id=product_id,
                    supplier_id=supplier_id,
                    answer=answer,
                    summary=extraction.customer_answer_summary,
                    customer_reply=composed_reply,
                )
            # PENDING_REVIEW: the escalation stays ANSWERED until the operator
            # approves or rejects it; the audit panel already flagged it.
        elif escalation is not None:
            # Model unavailable/invalid (or no catalog data): keep the legacy
            # answer flow so the client is never left waiting. Prueba #5: se
            # guarda bajo el tema que preguntó la escalación (procesador,
            # memoria RAM...), no bajo un cajón `dato_proveedor`.
            clean_answer = tcp_triage.strip_case_ids(answer)
            topic = tcp_triage.spec_topic(
                escalation.get("question"), clean_answer
            )
            catalog.enrich_specifications(conn, product_id, topic, clean_answer)
            retrieval.queue_reindex(product_id)
            sends = tcp_triage.resume_escalations(
                conn,
                product_id=product_id,
                supplier_id=supplier_id,
                answer=clean_answer,
                summary=(
                    extraction.customer_answer_summary
                    if extraction is not None
                    else clean_answer
                ),
                escalation_ids=[int(escalation["id"])],
                customer_reply=composed_reply,
            )

        _mark_tcp_processed(
            conn,
            message_id=message_id,
            supplier_id=supplier_id,
            kind=tcp_triage.classify(answer),
            details={
                "method": correlation.method,
                "ambiguous": correlation.ambiguous,
                "product_id": product_id,
                "mutation_id": mutation["id"] if mutation else None,
                "mutation_status": mutation["status"] if mutation else None,
            },
        )
    finally:
        conn.close()

    for client_conversation_id, outbound_id in sends:
        queue.enqueue(
            "send_message",
            {
                "conversation_id": client_conversation_id,
                "message_id": outbound_id,
            },
            priority=config.PRIORITY_CUSTOMER,
        )


# Backwards-compatible name for callers that imported the phase-3 handler.
tcp_reply = tcp_process


def _index_one(product_id: int) -> bool:
    conn = db.connect()
    try:
        return retrieval.index_product(conn, product_id)
    finally:
        conn.close()


def _index_all() -> dict:
    conn = db.connect()
    try:
        return retrieval.reindex_all(conn)
    finally:
        conn.close()


async def reindex_product(payload: dict) -> None:
    """Recompute one product embedding after a catalog mutation.

    Runs in a worker thread: ONNX inference must not block the event loop (and
    therefore customer replies). Missing model/library is a no-op by design.
    """
    product_id = payload.get("product_id")
    if product_id is None:
        raise queue.PermanentJobError("reindex_product job has no product_id")
    changed = await asyncio.to_thread(_index_one, int(product_id))
    log.debug("reindex_product %s changed=%s", product_id, changed)


async def reindex_all_products(payload: dict) -> None:
    """Low-priority full reindex; safe to enqueue when the model is missing."""
    stats = await asyncio.to_thread(_index_all)
    if stats["available"]:
        log.info(
            "reindex_all_products: %s indexed, %s skipped",
            stats["indexed"],
            stats["skipped"],
        )
    else:
        log.info("reindex_all_products skipped: embeddings unavailable")


def _broadcast_part_started(conn, part: str, post_id: int) -> bool:
    """D-07: an event marks a part as started before the network call.

    If the process dies mid-send, the requeued job sees the marker and does not
    publish that part again. The marker is cleared only when the call raises,
    because then the failure is known and the queue may safely retry.
    """
    row = conn.execute(
        """SELECT 1 FROM events
           WHERE type = ? AND entity = 'broadcast_posts' AND entity_id = ?
           LIMIT 1""",
        (f"broadcast_{part}_started", post_id),
    ).fetchone()
    return row is not None


def _mark_broadcast_part(conn, part: str, post_id: int) -> None:
    events.log(
        conn,
        "bot",
        f"broadcast_{part}_started",
        entity="broadcast_posts",
        entity_id=post_id,
        details={"post_id": post_id, "part": part},
    )
    conn.commit()


def _clear_broadcast_part(conn, part: str, post_id: int) -> None:
    conn.execute(
        """DELETE FROM events
           WHERE type = ? AND entity = 'broadcast_posts' AND entity_id = ?""",
        (f"broadcast_{part}_started", post_id),
    )
    conn.commit()


async def send_broadcast(payload: dict) -> None:
    """Publish one queued campaign post in one group."""
    post_id = payload.get("post_id")
    if post_id is None:
        raise queue.PermanentJobError("broadcast job has no post_id")
    broadcast_id = payload["broadcast_id"]
    group_id = payload["group_id"]

    conn = db.connect()
    try:
        post = conn.execute(
            "SELECT * FROM broadcast_posts WHERE id = ?", (post_id,)
        ).fetchone()
        if post is None:
            raise queue.PermanentJobError(f"broadcast post {post_id} not found")
        if post["status"] in ("SENT", "FAILED"):
            log.debug("broadcast post %s is already %s; skipping", post_id, post["status"])
            return
        broadcast = broadcasts_domain.get_broadcast(conn, broadcast_id)
        group = broadcasts_domain.get_group(conn, group_id)
        text = post["sent_text"] or ""
        image_path = post["image_path"]
    finally:
        conn.close()

    if not broadcast.get("enabled", 1):
        conn = db.connect()
        try:
            broadcasts_domain.record_result(conn, post_id, "FAILED", "broadcast disabled")
        finally:
            conn.close()
        return
    if group["status"] != "ACTIVE":
        conn = db.connect()
        try:
            broadcasts_domain.record_result(
                conn, post_id, "FAILED", f"group is {group['status']}"
            )
        finally:
            conn.close()
        return

    sender = channels.get_sender(group["sender"])
    if sender is None:
        raise queue.PermanentJobError(f"unknown sender '{group['sender']}'")

    await _check_token_bucket(sender)

    abs_image = None
    if image_path:
        candidate = config.DATA_DIR / image_path
        if candidate.is_file():
            abs_image = str(candidate)
        else:
            log.warning(
                "broadcast %s: image %s missing; sending text only", broadcast_id, image_path
            )

    conn = db.connect()
    try:
        if abs_image and len(text) <= 1024:
            image_caption_done = _broadcast_part_started(conn, "image_caption", post_id)
            image_done = text_done = False
        elif abs_image:
            image_caption_done = False
            image_done = _broadcast_part_started(conn, "image", post_id)
            text_done = _broadcast_part_started(conn, "text", post_id)
        else:
            image_caption_done = image_done = False
            text_done = _broadcast_part_started(conn, "text", post_id)
    finally:
        conn.close()

    try:
        if abs_image and len(text) <= 1024:
            if not image_caption_done:
                conn = db.connect()
                try:
                    _mark_broadcast_part(conn, "image_caption", post_id)
                finally:
                    conn.close()
                try:
                    await sender.send_image(
                        group["target"], abs_image, caption=text
                    )
                except Exception:
                    conn = db.connect()
                    try:
                        _clear_broadcast_part(conn, "image_caption", post_id)
                    finally:
                        conn.close()
                    raise
        elif abs_image:
            if not image_done:
                conn = db.connect()
                try:
                    _mark_broadcast_part(conn, "image", post_id)
                finally:
                    conn.close()
                try:
                    await sender.send_image(
                        group["target"], abs_image, caption=None
                    )
                except Exception:
                    conn = db.connect()
                    try:
                        _clear_broadcast_part(conn, "image", post_id)
                    finally:
                        conn.close()
                    raise
            if not text_done:
                conn = db.connect()
                try:
                    _mark_broadcast_part(conn, "text", post_id)
                finally:
                    conn.close()
                try:
                    await sender.send_text(group["target"], text)
                except Exception:
                    conn = db.connect()
                    try:
                        _clear_broadcast_part(conn, "text", post_id)
                    finally:
                        conn.close()
                    raise
        elif not text_done:
            conn = db.connect()
            try:
                _mark_broadcast_part(conn, "text", post_id)
            finally:
                conn.close()
            try:
                await sender.send_text(group["target"], text)
            except Exception:
                conn = db.connect()
                try:
                    _clear_broadcast_part(conn, "text", post_id)
                finally:
                    conn.close()
                raise
    except Exception as exc:  # noqa: BLE001 - classified below
        permanent = isinstance(exc, queue.PermanentJobError)
        rate_limited = isinstance(exc, queue.RateLimited)
        conn = db.connect()
        try:
            if permanent:
                broadcasts_domain.record_result(conn, post_id, "FAILED", str(exc)[:500])
            elif rate_limited:
                # Telegram asked us to wait: keep the post QUEUED and do not
                # burn its attempts. The queue will retry after the cooldown.
                conn.execute(
                    "UPDATE broadcast_posts SET error = ? WHERE id = ?",
                    (str(exc)[:500], post_id),
                )
                conn.commit()
            else:
                conn.execute(
                    """UPDATE broadcast_posts
                       SET attempts = attempts + 1, error = ? WHERE id = ?""",
                    (str(exc)[:500], post_id),
                )
                conn.commit()
        finally:
            conn.close()
        if permanent or rate_limited:
            raise
        if isinstance(exc, (TimeoutError, ConnectionError, OSError)):
            raise
        raise queue.PermanentJobError(str(exc)) from exc

    conn = db.connect()
    try:
        broadcasts_domain.record_result(conn, post_id, "SENT")
    finally:
        conn.close()


async def resolve_supplier_peer(payload: dict) -> None:
    """Learn the numeric Telegram id of a supplier after it is created/edited.

    Enqueued by the catalog routes so a save never waits on Telegram. Idempotent:
    it returns as soon as the row already has a peer. Offline/dummy setups are a
    no-op instead of a retry storm; the passive path learns it from a reply.
    """
    supplier_id = payload.get("supplier_id")
    if supplier_id is None:
        raise queue.PermanentJobError("resolve_supplier_peer job has no supplier_id")
    supplier_id = int(supplier_id)

    conn = db.connect()
    try:
        supplier = catalog.get_supplier(conn, supplier_id)
    finally:
        conn.close()

    handle = supplier.get("telegram_id")
    if not handle or supplier.get("telegram_peer_id"):
        return

    from cuadra.channels import telegram_user

    if not telegram_user.available():
        log.info(
            "skipping peer resolve for supplier %s: userbot not connected", supplier_id
        )
        return

    await _check_token_bucket(telegram_user)
    try:
        peer = await telegram_user.resolve_peer(handle)
    except Exception:  # noqa: BLE001 - the queue owns retries/backoff here
        log.warning("could not resolve peer for supplier %s", supplier_id, exc_info=True)
        raise
    if not peer:
        return

    conn = db.connect()
    try:
        catalog.set_supplier_telegram_peer(conn, supplier_id, peer)
        events.log(
            conn,
            "system",
            "supplier_peer_resolved",
            entity="suppliers",
            entity_id=supplier_id,
            details={"telegram_id": handle, "peer_id": peer, "source": "save"},
        )
    finally:
        conn.close()
    log.info("learned telegram peer %s for supplier %s on save", peer, supplier_id)
