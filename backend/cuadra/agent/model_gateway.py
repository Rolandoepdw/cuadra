"""Ordered v2 model gateway.

The catalog is the source of truth: visible, available models of enabled
providers are tried by `pinned` first, then by ascending `priority`. A model
failure advances to the next entry; there is no hidden local/deterministic
fallback. If every entry fails, the turn fails.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from cuadra import config
from cuadra.ai import llm, llm_catalog, llm_profiles


class GatewayConfigError(RuntimeError):
    """The catalog has no usable model; retrying the same turn will not help."""


class GatewayDeadlineExceeded(llm.LLMUnavailable):
    """The global deadline expired before another model could be tried."""


class GatewayUnavailable(llm.LLMUnavailable):
    """Every model in the ordered list failed."""


@dataclass(frozen=True)
class ModelChoice:
    model_db_id: int
    provider_id: int
    provider_name: str
    provider_kind: str
    model_id: str
    base_url: str
    api_key: str
    priority: int
    pinned: bool


@dataclass(frozen=True)
class GatewayResponse:
    content: str
    model: str
    provider: str
    model_db_id: int
    attempts: int
    latency_ms: int


def _choice(row) -> ModelChoice:
    return ModelChoice(
        model_db_id=int(row["model_db_id"]),
        provider_id=int(row["provider_id"]),
        provider_name=str(row["provider_name"]),
        provider_kind=str(row["provider_kind"]),
        model_id=str(row["model_id"]),
        base_url=str(row["base_url"] or ""),
        api_key=str(row["api_key"] or ""),
        priority=int(row["priority"] or 100),
        pinned=bool(row["pinned"]),
    )


def ordered_models(conn) -> list[ModelChoice]:
    """Active model first, then pinned models, then ascending priority."""
    rows = conn.execute(
        """SELECT m.id AS model_db_id, m.model_id, m.priority, m.pinned,
                  p.id AS provider_id, p.name AS provider_name,
                  p.kind AS provider_kind, p.base_url, p.api_key
             FROM llm_models m
             JOIN llm_providers p ON p.id = m.provider_id
            WHERE m.visible = 1 AND m.available = 1 AND p.enabled = 1
            ORDER BY m.pinned DESC, m.priority ASC,
                     CASE p.kind WHEN 'local' THEN 1 ELSE 0 END,
                     p.id, m.model_id COLLATE NOCASE"""
    ).fetchall()
    choices = [_choice(row) for row in rows]
    active_id = llm_catalog.active_model_id(conn)
    if active_id is not None:
        active = [choice for choice in choices if choice.model_db_id == active_id]
        if active:
            choices = active + [
                choice for choice in choices if choice.model_db_id != active_id
            ]
    return choices


def profile_for(choice: ModelChoice) -> llm_profiles.LlmProfile:
    """Build the transport profile for one catalog entry."""
    if choice.provider_kind == llm_profiles.local_kind():
        return llm_profiles.LlmProfile(
            mode=llm_profiles.LOCAL,
            provider="openai",
            base_url=choice.base_url or config.LLM_LOCAL_BASE_URL,
            api_key=choice.api_key or config.LLM_LOCAL_API_KEY,
            model=choice.model_id,
            managed=True,
        )
    return llm_profiles.LlmProfile(
        mode=llm_profiles.REMOTE,
        provider=choice.provider_kind,
        base_url=choice.base_url,
        api_key=choice.api_key,
        model=choice.model_id,
        managed=False,
    )


def _record_attempt(
    conn,
    choice: ModelChoice,
    attempt: int,
    *,
    ok: bool,
    latency_ms: int,
    conversation_id: int | None,
    error: str | None = None,
) -> None:
    with conn:
        conn.execute(
            """INSERT INTO llm_attempts
               (conversation_id, provider_id, provider, model_id, attempt,
                priority, ok, error, latency_ms)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                conversation_id,
                choice.provider_id,
                choice.provider_name,
                choice.model_id,
                attempt,
                choice.priority,
                1 if ok else 0,
                (error or "")[:1000] or None,
                latency_ms,
            ),
        )


async def complete(
    conn,
    messages: list[dict],
    *,
    schema: dict | None = None,
    json_object: bool = False,
    temperature: float | None = None,
    purpose: str = "other",
    schema_name: str | None = None,
    conversation_id: int | None = None,
    deadline_s: float | None = None,
    timeout_s: float | None = None,
) -> GatewayResponse:
    """Try the ordered list under one global deadline; record every attempt."""
    models = ordered_models(conn)
    if not models:
        raise GatewayConfigError("no visible/available model configured")

    budget = config.AGENT_LLM_DEADLINE_S if deadline_s is None else float(deadline_s)
    deadline = time.monotonic() + max(0.0, budget)
    failures: list[str] = []
    last_error: Exception | None = None

    for attempt, choice in enumerate(models, start=1):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            detail = "; ".join(failures) or "no model was tried"
            raise GatewayDeadlineExceeded(
                f"model deadline expired after {budget:.0f}s ({detail})"
            ) from last_error
        call_timeout = min(
            float(timeout_s or config.LLM_TIMEOUT_S), max(0.1, remaining)
        )
        started = time.perf_counter()
        try:
            content = await llm.chat(
                messages,
                schema=schema,
                json_object=json_object,
                temperature=temperature,
                timeout=call_timeout,
                purpose=purpose,
                schema_name=schema_name,
                conversation_id=conversation_id,
                profile=profile_for(choice),
            )
        except Exception as exc:  # noqa: BLE001 - one model failure advances
            latency_ms = int((time.perf_counter() - started) * 1000)
            last_error = exc
            failures.append(f"{choice.model_id}: {type(exc).__name__}")
            _record_attempt(
                conn,
                choice,
                attempt,
                ok=False,
                latency_ms=latency_ms,
                conversation_id=conversation_id,
                error=f"{type(exc).__name__}: {exc}",
            )
            continue

        latency_ms = int((time.perf_counter() - started) * 1000)
        _record_attempt(
            conn,
            choice,
            attempt,
            ok=True,
            latency_ms=latency_ms,
            conversation_id=conversation_id,
        )
        return GatewayResponse(
            content=content,
            model=choice.model_id,
            provider=choice.provider_name,
            model_db_id=choice.model_db_id,
            attempts=attempt,
            latency_ms=latency_ms,
        )

    raise GatewayUnavailable(
        "all configured models failed: " + "; ".join(failures)
    ) from last_error


def chat_fn(conn, *, conversation_id: int | None = None, **fixed: Any):
    """Adapt `complete` to the `llm.compose/classify_light` chat seam."""

    async def send(messages: list[dict], **kwargs: Any) -> str:
        options = {**fixed, **kwargs}
        conversation = options.pop("conversation_id", conversation_id)
        response = await complete(
            conn,
            messages,
            conversation_id=conversation,
            **options,
        )
        return response.content

    return send
