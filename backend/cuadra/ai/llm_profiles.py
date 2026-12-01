"""Active LLM profile: remote provider or managed local llama.cpp.

The active mode lives in the settings table so the dashboard can switch it
without a restart and the choice survives one. A real process environment
variable ``CUADRA_LLM_MODE`` (set by ``start_cuadra.ps1 -LocalLlm``) forces the
mode for that run only; it does not overwrite the persisted choice.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from cuadra import config, db
from cuadra.ai import llm_catalog
from cuadra.domain import settings

REMOTE = "remote"
LOCAL = "local"
MODES = (REMOTE, LOCAL)

# Forced only by a real process env var captured before .env was loaded.
_forced_mode = config.LLM_MODE_ENV or None


@dataclass(frozen=True)
class LlmProfile:
    mode: str
    provider: str
    base_url: str
    api_key: str
    model: str
    managed: bool


@dataclass(frozen=True)
class RemoteConfig:
    provider: str
    base_url: str
    model: str
    api_key: str


def remote_config(conn=None) -> RemoteConfig:
    """Remote endpoint: dashboard overrides, then the .env defaults."""
    own_conn = conn is None
    if own_conn:
        conn = db.connect()
    try:
        provider = settings.get(conn, settings.LLM_REMOTE_PROVIDER_KEY) or config.LLM_PROVIDER
        base_url = settings.get(conn, settings.LLM_REMOTE_BASE_URL_KEY) or config.LLM_BASE_URL
        model = settings.get(conn, settings.LLM_REMOTE_MODEL_KEY) or config.LLM_MODEL
        api_key = settings.get(conn, settings.LLM_REMOTE_API_KEY_KEY)
        if api_key is None:
            api_key = config.LLM_API_KEY
    finally:
        if own_conn:
            conn.close()
    if provider not in ("openai", "ollama"):
        provider = "openai"
    return RemoteConfig(
        provider=provider,
        base_url=base_url.strip().rstrip("/"),
        model=model.strip(),
        api_key=api_key or "",
    )


def save_remote_config(
    conn,
    *,
    provider: str,
    base_url: str,
    model: str,
    api_key: str | None = None,
    clear_api_key: bool = False,
) -> RemoteConfig:
    """Persist the remote provider. A blank api_key keeps the current one."""
    if provider not in ("openai", "ollama"):
        raise ValueError("provider must be 'openai' or 'ollama'")
    clean_url = base_url.strip().rstrip("/")
    clean_model = model.strip()
    if not clean_url:
        raise ValueError("base_url is required")
    if not clean_model:
        raise ValueError("model is required")
    settings.set(conn, settings.LLM_REMOTE_PROVIDER_KEY, provider)
    settings.set(conn, settings.LLM_REMOTE_BASE_URL_KEY, clean_url)
    settings.set(conn, settings.LLM_REMOTE_MODEL_KEY, clean_model)
    if clear_api_key:
        settings.set(conn, settings.LLM_REMOTE_API_KEY_KEY, "")
    elif api_key is not None:
        settings.set(conn, settings.LLM_REMOTE_API_KEY_KEY, api_key.strip())
    return remote_config(conn)


def clear_remote_config(conn) -> RemoteConfig:
    """Drop dashboard overrides so the .env remote profile is used again."""
    keys = (
        settings.LLM_REMOTE_PROVIDER_KEY,
        settings.LLM_REMOTE_BASE_URL_KEY,
        settings.LLM_REMOTE_MODEL_KEY,
        settings.LLM_REMOTE_API_KEY_KEY,
    )
    conn.execute(
        f"DELETE FROM settings WHERE key IN ({', '.join('?' for _ in keys)})",
        keys,
    )
    conn.commit()
    return remote_config(conn)


def active_mode(conn=None) -> str:
    """Active model's provider kind, then the legacy mode setting."""
    own_conn = conn is None
    if own_conn:
        conn = db.connect()
    try:
        selected = llm_catalog.active_model(conn)
        if selected:
            return LOCAL if selected["provider_kind"] == local_kind() else REMOTE
        if _forced_mode in MODES:
            return _forced_mode
        value = settings.get(conn, settings.LLM_MODE_KEY)
    finally:
        if own_conn:
            conn.close()
    return value if value in MODES else config.LLM_MODE_DEFAULT


def local_kind() -> str:
    """Small indirection keeps the catalog kind string in one place."""
    return llm_catalog.LOCAL_KIND


def ensure_mode(conn) -> str:
    """Initialise the persisted mode once; a forced run does not write it."""
    if _forced_mode in MODES:
        return _forced_mode
    value = settings.get(conn, settings.LLM_MODE_KEY)
    if value not in MODES:
        settings.set(conn, settings.LLM_MODE_KEY, config.LLM_MODE_DEFAULT)
        return config.LLM_MODE_DEFAULT
    return value


def set_active_mode(conn, mode: str) -> str:
    """Persist the operator's choice and clear the one-run override."""
    global _forced_mode
    if mode not in MODES:
        raise ValueError(f"invalid LLM mode: {mode!r}")
    settings.set(conn, settings.LLM_MODE_KEY, mode)
    _forced_mode = None
    return mode


def _available_local_models() -> list[Path]:
    if not config.LLM_MODELS_DIR.is_dir():
        return []
    return sorted(config.LLM_MODELS_DIR.glob("*.gguf"))


def _is_local_model(name: str | None) -> bool:
    if not name:
        return False
    candidate = Path(name)
    if candidate.is_file():
        return True
    return (config.LLM_MODELS_DIR / name).is_file()


def local_model_name(conn=None) -> str:
    """The GGUF the local engine would use, never the remote model name."""
    own_conn = conn is None
    if own_conn:
        conn = db.connect()
    try:
        selected = llm_catalog.active_model(conn)
        if selected and selected["provider_kind"] == llm_catalog.LOCAL_KIND:
            return selected["model_id"]
        chosen = settings.get(conn, settings.LLM_MODEL_KEY)
    finally:
        if own_conn:
            conn.close()
    for candidate in (chosen, config.LLM_LOCAL_MODEL):
        if _is_local_model(candidate):
            return Path(candidate).name
    models = _available_local_models()
    if models:
        return models[0].name
    if config.LLM_MODEL_PATH:
        return Path(config.LLM_MODEL_PATH).name
    return config.LLM_LOCAL_MODEL or ""


def local_available() -> bool:
    """True when the operator may start the managed local engine."""
    return bool(
        config.LLM_MANAGE
        and (_available_local_models() or Path(config.LLM_MODEL_PATH).is_file())
    )


def profile(mode: str | None = None, conn=None) -> LlmProfile:
    """Resolve the selected catalog model, then the legacy two-profile mode."""
    own_conn = conn is None
    if own_conn:
        conn = db.connect()
    try:
        selected = None if mode else llm_catalog.active_model(conn)
        if selected:
            if selected["provider_kind"] == llm_catalog.LOCAL_KIND:
                return LlmProfile(
                    mode=LOCAL,
                    provider="openai",
                    base_url=config.LLM_LOCAL_BASE_URL,
                    api_key=config.LLM_LOCAL_API_KEY,
                    model=selected["model_id"],
                    managed=True,
                )
            return LlmProfile(
                mode=REMOTE,
                provider=selected["provider_kind"],
                base_url=selected["base_url"],
                api_key=selected["api_key"],
                model=selected["model_id"],
                managed=False,
            )
        mode = mode or active_mode(conn)
        if mode == LOCAL:
            return LlmProfile(
                mode=LOCAL,
                provider="openai",
                base_url=config.LLM_LOCAL_BASE_URL,
                api_key=config.LLM_LOCAL_API_KEY,
                model=local_model_name(conn),
                managed=True,
            )
        remote = remote_config(conn)
        return LlmProfile(
            mode=REMOTE,
            provider=remote.provider,
            base_url=remote.base_url,
            api_key=remote.api_key,
            model=remote.model,
            managed=False,
        )
    finally:
        if own_conn:
            conn.close()
