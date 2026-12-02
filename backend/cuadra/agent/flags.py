"""Engine selection with per-conversation overrides and instant rollback."""

from __future__ import annotations

from cuadra import config
from cuadra.domain import conversations, settings

ENGINES = ("v1", "v2")
ENGINE_KEY = "agent.engine"
CONTEXT_KEY = "agent_engine"


def _valid(value: str | None) -> str | None:
    value = (value or "").strip().lower()
    return value if value in ENGINES else None


def global_engine(conn) -> str:
    """Persisted setting, then the process default."""
    return (
        _valid(settings.get(conn, ENGINE_KEY))
        or _valid(config.AGENT_ENGINE)
        or "v1"
    )


def engine_for(conn, conversation: dict) -> str:
    """Conversation override, then persisted setting, then process default."""
    context = conversations.get_context(conn, int(conversation["id"]))
    override = _valid(context.get(CONTEXT_KEY))
    if override is not None:
        return override
    return global_engine(conn)


def conversation_override(conn, conversation: dict) -> str | None:
    context = conversations.get_context(conn, int(conversation["id"]))
    return _valid(context.get(CONTEXT_KEY))


def set_engine(conn, engine: str) -> str:
    """Persist the process-wide engine switch used by the next turn."""
    value = _valid(engine)
    if value is None:
        raise ValueError(f"invalid engine: {engine!r}")
    settings.set(conn, ENGINE_KEY, value)
    return value


def set_conversation_engine(conn, conversation_id: int, engine: str | None) -> str:
    """Pin or clear one conversation; an empty value removes the override."""
    context = conversations.get_context(conn, int(conversation_id))
    if engine is None or not str(engine).strip():
        context.pop(CONTEXT_KEY, None)
        conversations.set_context(conn, int(conversation_id), context)
        return engine_for(conn, conversations.get_conversation(conn, int(conversation_id)))
    value = _valid(engine)
    if value is None:
        raise ValueError(f"invalid engine: {engine!r}")
    context[CONTEXT_KEY] = value
    conversations.set_context(conn, int(conversation_id), context)
    return value
