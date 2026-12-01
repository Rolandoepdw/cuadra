"""LLM client: structured NLU (JSON) plus free-form reply generation.

Two transports, chosen by config.LLM_PROVIDER:

- ``openai``: any OpenAI-compatible ``/chat/completions`` endpoint. This is the
  default and points at Cuadra's own llama.cpp server (also works with LM Studio,
  vLLM, ...). Structured output uses ``response_format`` + ``json_schema``.
- ``ollama``: the native ``/api/chat`` endpoint, using Ollama's ``format`` field.

The LLM never decides by free generation what to answer for the common cases —
the pipeline does (doc 01 §6). Here we only talk to the model and validate output.
"""

import asyncio
import json
import logging
import time
from typing import Awaitable, Callable, Literal

import httpx
from pydantic import BaseModel, Field, ValidationError, field_validator

from cuadra import config
from cuadra.ai import llm_profiles, prompts, tracing
from cuadra.ai.tools.base import ToolCall

log = logging.getLogger("cuadra.llm")

ChatFn = Callable[..., Awaitable[str]]

# H-24: short pause before retrying a compose whose TCP connection was reset.
COMPOSE_RETRY_DELAY_S = 1.0

# Serialize calls to the single-slot llama.cpp server (-np 1). Multiple
# concurrent queue workers would otherwise pile requests on the server socket.
_llm_semaphore = asyncio.Semaphore(1)


INTENTS = (
    "consulta_precio",
    "consulta_stock",
    "consulta_dato",
    "comparar",
    "comprar",
    "queja",
    "otro",
)


class LLMUnavailable(ConnectionError):
    """The model server is down or unreachable (transient — the queue retries)."""


class LLMInvalidOutput(Exception):
    """The model answered twice with invalid JSON for a structured task."""


# El modelo a veces devuelve el string "null" en lugar de JSON null (prueba #2,
# 2026-11-16). Si se cuela, el pipeline lo lee como "el cliente nombró un
# producto que no existe" y tira la venta en curso, así que se normaliza aquí.
_NULLISH = frozenset(
    {"", "null", "none", "nil", "ninguno", "ninguna", "n/a", "na", "-", "sin producto"}
)


def _clean_nullish(value):
    """Turn ``None``/``"null"``/``""`` into ``None``; leave anything else alone."""
    if value is None:
        return None
    if not isinstance(value, str):
        return value
    text = value.strip().strip("\"'").strip()
    return None if text.casefold() in _NULLISH else text


class Intent(BaseModel):
    intencion: Literal[
        "consulta_precio",
        "consulta_stock",
        "consulta_dato",
        "comparar",
        "comprar",
        "queja",
        "otro",
    ]
    producto: str | None = None
    datos_faltantes: list[str] = Field(default_factory=list)
    confianza: float = Field(default=0.0, ge=0.0, le=1.0)
    cantidad: int | None = Field(default=None, ge=1)

    @field_validator("producto", mode="before")
    @classmethod
    def _normalize_producto(cls, value):
        return _clean_nullish(value)

    @field_validator("datos_faltantes", mode="before")
    @classmethod
    def _normalize_datos(cls, value):
        if not isinstance(value, list):
            return value
        return [item for item in (_clean_nullish(entry) for entry in value) if item]

    @field_validator("cantidad", mode="before")
    @classmethod
    def _normalize_cantidad(cls, value):
        cleaned = _clean_nullish(value)
        if cleaned is None:
            return None
        try:
            number = int(cleaned)
        except (TypeError, ValueError):
            return None
        return number if number >= 1 else None


INTENT_SCHEMA = {
    "type": "object",
    "properties": {
        "intencion": {"type": "string", "enum": list(INTENTS)},
        "producto": {"type": ["string", "null"]},
        "datos_faltantes": {"type": "array", "items": {"type": "string"}},
        "confianza": {"type": "number", "minimum": 0.0, "maximum": 1.0},
        "cantidad": {"type": ["integer", "null"], "minimum": 1},
    },
    "required": ["intencion", "producto", "datos_faltantes", "confianza", "cantidad"],
    "additionalProperties": False,
}


def _headers(profile: llm_profiles.LlmProfile | None = None) -> dict:
    profile = profile or llm_profiles.profile()
    headers = (
        {"Authorization": f"Bearer {profile.api_key}"}
        if profile.api_key
        else {}
    )
    if "opencode.ai/inference/go" in profile.base_url:
        # Go routes by session and rejects requests without it. Other
        # OpenAI-compatible providers ignore these headers.
        headers["User-Agent"] = "cuadra-core/1.0"
        headers["x-opencode-session"] = config.LLM_SESSION_ID
    return headers


def _chat_url(profile: llm_profiles.LlmProfile | None = None) -> str:
    profile = profile or llm_profiles.profile()
    if profile.provider == "ollama":
        return f"{profile.base_url}/api/chat"
    return f"{profile.base_url}/chat/completions"


def _models_url(profile: llm_profiles.LlmProfile | None = None) -> str:
    profile = profile or llm_profiles.profile()
    if profile.provider == "ollama":
        return f"{profile.base_url}/api/tags"
    return f"{profile.base_url}/models"


def _extract_content(
    data: dict, profile: llm_profiles.LlmProfile | None = None
) -> str:
    profile = profile or llm_profiles.profile()
    if profile.provider == "ollama":
        return (data.get("message") or {}).get("content", "")
    choices = data.get("choices") or [{}]
    return (choices[0].get("message") or {}).get("content", "")


def _usage(data: dict) -> tuple[int | None, int | None]:
    """Token counts from either transport, when the backend reports them."""
    usage = data.get("usage") or {}
    prompt = usage.get("prompt_tokens", data.get("prompt_eval_count"))
    output = usage.get("completion_tokens", data.get("eval_count"))
    return (
        prompt if isinstance(prompt, int) else None,
        output if isinstance(output, int) else None,
    )


async def _post_chat(
    client: httpx.AsyncClient,
    payload: dict,
    structured: bool,
    profile: llm_profiles.LlmProfile | None = None,
) -> dict:
    profile = profile or llm_profiles.profile()
    async with _llm_semaphore:
        response = await client.post(
            _chat_url(profile), json=payload, headers=_headers(profile)
        )
        if response.status_code == 400 and structured:
            # Some endpoints reject response_format/format: retry as plain text.
            payload = {k: v for k, v in payload.items() if k not in ("response_format", "format")}
            response = await client.post(
                _chat_url(profile), json=payload, headers=_headers(profile)
            )
        response.raise_for_status()
        return response.json()


async def chat(
    messages: list[dict],
    *,
    schema: dict | None = None,
    json_object: bool = False,
    temperature: float | None = None,
    timeout: float | None = None,
    purpose: str = "other",
    schema_name: str | None = None,
    conversation_id: int | None = None,
    job_id: int | None = None,
    profile: llm_profiles.LlmProfile | None = None,
) -> str:
    """Single completion. ``schema`` (OpenAI-style JSON Schema) or ``json_object``
    request structured output where the backend supports it.

    Every call is persisted to ``llm_calls`` (redacted) so phase 0 can measure
    the agent. ``purpose`` labels the call in that table. An explicit ``profile``
    lets the v2 gateway try one catalog model without changing the active one.
    """
    temp = config.LLM_TEMPERATURE if temperature is None else temperature
    profile = profile or llm_profiles.profile()
    model = profile.model
    payload: dict = {
        "model": model,
        "messages": messages,
        "stream": False,
        "temperature": temp,
    }
    structured = False
    if profile.provider == "ollama":
        payload["options"] = {"temperature": temp, "num_ctx": config.LLM_CTX}
        if schema is not None:
            payload["format"] = schema
            structured = True
        elif json_object:
            payload["format"] = "json"
            structured = True
    else:
        if schema is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": schema_name or "output",
                    "strict": True,
                    "schema": schema,
                },
            }
            structured = True
        elif json_object:
            payload["response_format"] = {"type": "json_object"}
            structured = True

    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=timeout or config.LLM_TIMEOUT_S) as client:
            data = await _post_chat(client, payload, structured, profile)
    except Exception as exc:  # noqa: BLE001 — everything here is transient/network
        latency_ms = int((time.perf_counter() - started) * 1000)
        tracing.record_call(
            purpose=purpose,
            model=model,
            schema_name=schema_name,
            conversation_id=conversation_id,
            job_id=job_id,
            latency_ms=latency_ms,
            ok=False,
            error=f"{type(exc).__name__}: {exc}",
            messages=messages,
        )
        raise LLMUnavailable(f"llm request failed ({profile.provider}): {exc}") from exc

    latency_ms = int((time.perf_counter() - started) * 1000)
    content = _extract_content(data, profile).strip()
    prompt_tokens, output_tokens = _usage(data)
    tracing.record_call(
        purpose=purpose,
        model=model,
        schema_name=schema_name,
        conversation_id=conversation_id,
        job_id=job_id,
        prompt_tokens=prompt_tokens,
        output_tokens=output_tokens,
        latency_ms=latency_ms,
        ok=True,
        messages=messages,
        completion=content,
    )
    return content


def _model_names(data: dict | list, provider: str) -> list[str]:
    """Normalize OpenAI (`data[].id`) and Ollama (`models[].name`) payloads."""
    if isinstance(data, list):
        entries = data
    elif isinstance(data, dict):
        entries = data.get("models") if provider == "ollama" else data.get("data")
        if entries is None:
            entries = data.get("models") or data.get("data") or []
    else:
        return []
    names: list[str] = []
    for entry in entries if isinstance(entries, list) else []:
        if isinstance(entry, str):
            name = entry
        elif isinstance(entry, dict):
            name = entry.get("id") or entry.get("name")
        else:
            name = None
        if name:
            names.append(str(name))
    return sorted(set(names))


async def fetch_models(profile: llm_profiles.LlmProfile) -> list[str]:
    """Ask the provider for its model catalog. Never logs the API key."""
    async with httpx.AsyncClient(timeout=12) as client:
        response = await client.get(
            _models_url(profile), headers=_headers(profile)
        )
        response.raise_for_status()
        data = response.json()
    return _model_names(data, profile.provider)


async def health(profile: llm_profiles.LlmProfile | None = None) -> dict:
    """Probe an endpoint (active by default). Returns status ok/unreachable/error_NNN."""
    profile = profile or llm_profiles.profile()
    try:
        async with httpx.AsyncClient(timeout=3) as client:
            response = await client.get(
                _models_url(profile), headers=_headers(profile)
            )
        if response.status_code == 200:
            return {"status": "ok"}
        return {"status": f"error_{response.status_code}"}
    except Exception:  # noqa: BLE001
        return {"status": "unreachable"}


async def is_available() -> bool:
    return (await health())["status"] == "ok"


async def classify(
    base_messages: list[dict],
    last_message: str,
    *,
    conversation_id: int | None = None,
) -> Intent:
    """NLU with one retry including the validation error (doc 03 §2)."""
    task = {
        "role": "user",
        "content": f"{prompts.NLU_TASK}\n\nMENSAJE DEL CLIENTE:\n{last_message}",
    }
    messages = [*base_messages, task]
    raw = await chat(
        messages,
        schema=INTENT_SCHEMA,
        schema_name="intent",
        temperature=0.0,
        purpose="intent",
        conversation_id=conversation_id,
    )
    try:
        return Intent.model_validate_json(raw)
    except ValidationError as first_error:
        log.warning("NLU output invalid, retrying once: %s", first_error)
        correction = {
            "role": "user",
            "content": (
                "Tu respuesta anterior no validó contra el esquema JSON. "
                f"Error: {first_error.errors(include_url=False)}. "
                "Responde de nuevo SOLO con el JSON correcto."
            ),
        }
        retry = [*messages, {"role": "assistant", "content": raw}, correction]
        raw_retry = await chat(
            retry,
            schema=INTENT_SCHEMA,
            schema_name="intent",
            temperature=0.0,
            purpose="intent",
            conversation_id=conversation_id,
        )
        try:
            return Intent.model_validate_json(raw_retry)
        except ValidationError as second_error:
            raise LLMInvalidOutput(str(second_error)) from second_error


async def classify_light(
    base_messages: list[dict],
    text: str,
    *,
    conversation_id: int | None = None,
    chat_fn: ChatFn | None = None,
) -> Intent:
    """Lightweight NLU: minimal prompt for intent classification only.

    Uses NLU_TASK_LIGHT (~600 tokens) instead of the full system prompt
    (~2171 tokens). Intended for turns where we only need to classify, not
    compose a free-form reply.
    """
    send = chat_fn or chat
    task = {
        "role": "user",
        "content": prompts.NLU_TASK_LIGHT.format(text=text),
    }
    messages = [*base_messages, task]
    raw = await send(
        messages,
        schema=INTENT_SCHEMA,
        schema_name="intent",
        temperature=0.0,
        purpose="intent",
        conversation_id=conversation_id,
    )
    try:
        intent = Intent.model_validate_json(raw)
        # Trace: clasificación NLU
        tracing.trace_call(
            "llm.classify_light",
            {
                "text": text[:200],
                "message_count": len(messages),
                "conversation_id": conversation_id,
            },
            {
                "intencion": intent.intencion,
                "producto": intent.producto,
                "datos_faltantes": intent.datos_faltantes,
                "confianza": intent.confianza,
                "cantidad": intent.cantidad,
            },
            ok=True,
            conversation_id=conversation_id,
        )
        return intent
    except ValidationError as first_error:
        log.warning("NLU light output invalid, retrying once: %s", first_error)
        # The retry uses the same transport (v2 gateway or direct v1 chat).
        correction = {
            "role": "user",
            "content": (
                "Tu respuesta anterior no validó contra el esquema JSON. "
                f"Error: {first_error.errors(include_url=False)}. "
                "Responde de nuevo SOLO con el JSON correcto."
            ),
        }
        retry = [*messages, {"role": "assistant", "content": raw}, correction]
        raw_retry = await send(
            retry,
            schema=INTENT_SCHEMA,
            schema_name="intent",
            temperature=0.0,
            purpose="intent",
            conversation_id=conversation_id,
        )
        try:
            return Intent.model_validate_json(raw_retry)
        except ValidationError as second_error:
            raise LLMInvalidOutput(str(second_error)) from second_error


# --------------------------------------------------------------- tool planning
def _tool_plan_schema(allowed: list) -> dict:
    names = [spec.name for spec in allowed]
    return {
        "type": "object",
        "properties": {
            "calls": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "enum": names},
                        "args": {"type": "object"},
                    },
                    "required": ["name", "args"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["calls"],
        "additionalProperties": False,
    }


def _tool_plan_prompt(allowed: list, context: dict | None = None) -> str:
    lines = [
        "Elige solo las lecturas necesarias para responder al último mensaje.",
        "No inventes tools ni argumentos. Si no hace falta ninguna, devuelve "
        '{"calls": []}.',
        "Usa los ids del contexto del turno; no inventes ids.",
        "Ejemplos:",
        '- "¿tienen mouse inalámbrico?" -> {"calls":[{"name":"catalog.search",'
        '"args":{"query":"mouse inalámbrico"}}]}',
        '- "¿entregan en Playa?" (product_id=8) -> {"calls":[{"name":'
        '"zones.check","args":{"product_id":8,"zone":"Playa"}}]}',
        '- "¿mi pedido ya salió?" (order_code=V-000009) -> {"calls":[{"name":'
        '"sales.status","args":{"order_code":"V-000009"}}]}',
        '- "¿qué datos míos tienes?" (conversation_id=3) -> {"calls":[{"name":'
        '"memory.facts","args":{"conversation_id":3}}]}',
        '- "¿el almacén ya contestó?" (product_id=8) -> {"calls":[{"name":'
        '"escalations.status","args":{"product_id":8}}]}',
        '- "gracias" -> {"calls":[]}',
    ]
    if context:
        lines.append(
            "Contexto del turno: "
            + json.dumps(context, ensure_ascii=False, sort_keys=True)
        )
    lines.append("Tools disponibles:")
    for spec in allowed:
        schema = spec.input_model.model_json_schema() if spec.input_model else {}
        lines.append(
            f"- {spec.name}: {spec.description}\n"
            f"  args_schema={json.dumps(schema, ensure_ascii=False)}"
        )
    return "\n".join(lines)


# When the model omits an id, the deterministic layer fills it from the turn
# context. The model still chooses the tool and the free-text argument (zone,
# query); ids are never invented.
_CONTEXT_FILL = {
    "catalog.get": ("product_id",),
    "catalog.check_stock": ("product_id",),
    "zones.check": ("product_id",),
    "zones.list": ("product_id",),
    "logistics.eta": ("product_id",),
    "memory.facts": ("conversation_id",),
    "memory.summary": ("conversation_id",),
    "memory.profile": ("customer_id",),
    "sales.history": ("conversation_id",),
    "offers.pending": ("conversation_id",),
    "escalations.pending": ("conversation_id",),
    "escalations.status": ("product_id", "escalation_id"),
    "sales.status": ("order_code", "sale_id", "conversation_id"),
}


def _fill_from_context(name: str, args: dict, context: dict | None) -> dict:
    context = context or {}
    filled = dict(args or {})
    for key in _CONTEXT_FILL.get(name, ()):
        if filled.get(key) in (None, ""):
            value = context.get(key)
            if value is not None:
                filled[key] = value
    return filled


async def plan_tools(
    messages: list[dict],
    allowed: list,
    *,
    context: dict | None = None,
    conversation_id: int | None = None,
) -> list[ToolCall]:
    """Ask the model which read tools it would use (never executes them).

    The model sees only names, descriptions, input schemas and the compact turn
    context (ids); it never sees SQL or the catalog. Unknown names and invalid
    args are dropped so the deterministic policy stays the validator and the
    fallback.
    """
    reads = [spec for spec in allowed if spec.permission == "read"]
    if not reads:
        return []
    by_name = {spec.name: spec for spec in reads}
    system = {"role": "system", "content": _tool_plan_prompt(reads, context)}
    raw = await chat(
        [system, *messages],
        schema=_tool_plan_schema(reads),
        schema_name="tool_plan",
        temperature=0.0,
        purpose="tool_plan",
        conversation_id=conversation_id,
    )
    try:
        payload = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise LLMInvalidOutput(f"tool plan is not JSON: {exc}") from exc
    calls: list[ToolCall] = []
    for item in payload.get("calls") or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        spec = by_name.get(name)
        if spec is None:
            continue
        args = item.get("args") or {}
        if not isinstance(args, dict):
            continue
        args = _fill_from_context(name, args, context)
        if spec.input_model is not None:
            try:
                args = spec.input_model.model_validate(args).model_dump()
            except ValidationError:
                continue
        calls.append(ToolCall(name=name, args=args))
    return calls


async def compose(
    base_messages: list[dict],
    last_message: str,
    *,
    extra: str = "",
    conversation_id: int | None = None,
    chat_fn: ChatFn | None = None,
) -> str:
    send = chat_fn or chat
    instruction = prompts.COMPOSE_INSTRUCTION + (f"\n{extra}" if extra else "")
    messages = [
        *base_messages,
        {"role": "user", "content": f"{instruction}\n\nMENSAJE DEL CLIENTE:\n{last_message}"},
    ]
    try:
        reply = await send(messages, purpose="compose", conversation_id=conversation_id)
        # Trace: composición LLM
        tracing.trace_call(
            "llm.compose",
            {
                "last_message": last_message[:200],
                "extra": extra[:200] if extra else None,
                "message_count": len(messages),
                "conversation_id": conversation_id,
            },
            {
                "reply": reply[:500] if reply else None,
                "reply_length": len(reply) if reply else 0,
            },
            ok=True,
            conversation_id=conversation_id,
        )
        return reply
    except LLMUnavailable as exc:
        # H-24: after a hard restart the server may reset the connection of the
        # request orphaned by the dead core. One short retry avoids paying the
        # job queue's long backoff for a transport hiccup.
        if not isinstance(exc.__cause__, httpx.TransportError):
            raise
        log.warning("compose transport error (%s); retrying once", exc.__cause__)
        await asyncio.sleep(COMPOSE_RETRY_DELAY_S)
        return await send(messages, purpose="compose", conversation_id=conversation_id)


async def summarize(
    previous_summary: str | None,
    old_messages: list[dict],
    *,
    conversation_id: int | None = None,
) -> str:
    def line(message: dict) -> str:
        speaker = "Cliente" if message["direction"] == "INBOUND" else "Vendedor"
        body = message["body"] or "[" + message["type"] + "]"
        return f"{speaker}: {body}"

    transcript = "\n".join(line(m) for m in old_messages)
    parts = [prompts.SUMMARY_INSTRUCTION]
    if previous_summary:
        parts.append(f"RESUMEN ANTERIOR:\n{previous_summary}")
    parts.append(f"CONVERSACIÓN:\n{transcript}")
    raw = await chat(
        [
            {"role": "system", "content": prompts.SYSTEM_PROMPT},
            {"role": "user", "content": "\n\n".join(parts)},
        ],
        temperature=0.2,
        purpose="summary",
        conversation_id=conversation_id,
    )
    return raw.strip()


def estimate_tokens(messages: list[dict]) -> int:
    """Cheap ~3.5 chars/token estimate for Spanish (doc 01 §5)."""
    chars = sum(len(json.dumps(m, ensure_ascii=False)) for m in messages)
    return int(chars / 3.5)
