"""Local LLM management endpoints (PIN-protected).

GET  /api/llm/status   — active profile, managed/running, model, port, ctx, VRAM
GET  /api/llm/models   — GGUF models available in CUADRA_LLM_MODELS_DIR
GET  /api/llm/remote   — remote provider (API key masked)
PUT  /api/llm/remote   — save provider, URL, model and optional API key
DELETE /api/llm/remote — drop dashboard overrides and fall back to .env
POST /api/llm/remote/models — fetch the provider's model catalog
POST /api/llm/mode     — switch the active profile: {"mode": "remote"|"local"}
POST /api/llm/start    — start the managed server (optional {"model": "..."} )
POST /api/llm/stop     — stop it and free VRAM
POST /api/llm/restart  — restart, optionally switching model
POST /api/llm/model    — change the active model in place (restarts if running)
"""

import asyncio
import logging
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from cuadra import db
from cuadra.ai import llm, llm_catalog, llm_profiles, llm_server
from cuadra.api.auth import require_pin
from cuadra.domain import events

log = logging.getLogger("cuadra.llm_api")

router = APIRouter(prefix="/api/llm", dependencies=[Depends(require_pin)])


class ModelChoice(BaseModel):
    model: str | None = None


class CtxChoice(BaseModel):
    ctx: int | None = None


class ModeChoice(BaseModel):
    mode: Literal["remote", "local"]


class RemoteConfigIn(BaseModel):
    provider: Literal["openai", "ollama"]
    base_url: str
    model: str
    api_key: str | None = None
    clear_api_key: bool = False


class RemoteModelsIn(BaseModel):
    provider: Literal["openai", "ollama"] | None = None
    base_url: str | None = None
    api_key: str | None = None


class ProviderIn(BaseModel):
    name: str
    kind: Literal["openai", "ollama"]
    base_url: str
    api_key: str | None = None
    enabled: bool = True


class ProviderPatch(BaseModel):
    name: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    clear_api_key: bool = False
    enabled: bool | None = None


class ModelVisibleIn(BaseModel):
    visible: bool


class ActiveModelIn(BaseModel):
    model_db_id: int


def _fail(exc: Exception) -> HTTPException:
    if isinstance(exc, FileNotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, str(exc))
    if isinstance(exc, (RuntimeError, TimeoutError)):
        return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc))
    return HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))


async def _run(func, *args):
    try:
        return await asyncio.to_thread(func, *args)
    except Exception as exc:  # noqa: BLE001 — surfaced as a clean HTTP error
        raise _fail(exc) from exc


def _log(event_type: str, details: dict | None = None) -> None:
    """Record a manual LLM action in the audit trail (system window)."""
    conn = db.connect()
    try:
        events.log(conn, "system", event_type, entity="llm", details=details)
    finally:
        conn.close()


def _remote_summary(cfg: llm_profiles.RemoteConfig) -> dict:
    """Never return the API key; the UI only needs to know it exists."""
    return {
        "provider": cfg.provider,
        "base_url": cfg.base_url,
        "model": cfg.model,
        "api_key_set": bool(cfg.api_key),
    }


def _active_summary(active: dict | None) -> dict | None:
    if active is None:
        return None
    return {
        "model_db_id": active["model_db_id"],
        "model_id": active["model_id"],
        "display_name": active["display_name"],
        "provider_id": active["provider_id"],
        "provider_name": active["provider_name"],
        "provider_kind": active["provider_kind"],
        "base_url": active["base_url"],
    }


@router.get("/status")
async def llm_status() -> dict:
    return llm_server.status()


@router.get("/models")
async def llm_models() -> dict:
    models = llm_server.list_models()
    return {
        "models": models,
        "current": llm_profiles.local_model_name(),
        "mode": llm_profiles.active_mode(),
        "active": llm_profiles.profile().model,
    }


@router.get("/remote")
async def llm_remote_get() -> dict:
    conn = db.connect()
    try:
        cfg = llm_profiles.remote_config(conn)
    finally:
        conn.close()
    return _remote_summary(cfg)


@router.put("/remote")
async def llm_remote_save(payload: RemoteConfigIn) -> dict:
    def _save() -> llm_profiles.RemoteConfig:
        conn = db.connect()
        try:
            return llm_profiles.save_remote_config(
                conn,
                provider=payload.provider,
                base_url=payload.base_url,
                model=payload.model,
                api_key=(payload.api_key or None),
                clear_api_key=payload.clear_api_key,
            )
        finally:
            conn.close()

    cfg = await _run(_save)
    _log(
        "llm_remote_saved",
        {
            "provider": cfg.provider,
            "base_url": cfg.base_url,
            "model": cfg.model,
            "api_key_set": bool(cfg.api_key),
        },
    )
    return _remote_summary(cfg)


@router.delete("/remote")
async def llm_remote_reset() -> dict:
    def _reset() -> llm_profiles.RemoteConfig:
        conn = db.connect()
        try:
            return llm_profiles.clear_remote_config(conn)
        finally:
            conn.close()

    cfg = await _run(_reset)
    _log("llm_remote_reset")
    return _remote_summary(cfg)


@router.post("/remote/models")
async def llm_remote_models(draft: RemoteModelsIn | None = None) -> dict:
    conn = db.connect()
    try:
        cfg = llm_profiles.remote_config(conn)
    finally:
        conn.close()
    provider = draft.provider if draft and draft.provider else cfg.provider
    base_url = (
        draft.base_url.strip()
        if draft and draft.base_url and draft.base_url.strip()
        else cfg.base_url
    ).rstrip("/")
    api_key = cfg.api_key
    if draft and draft.api_key and draft.api_key.strip():
        api_key = draft.api_key.strip()
    profile = llm_profiles.LlmProfile(
        mode=llm_profiles.REMOTE,
        provider=provider,
        base_url=base_url,
        api_key=api_key,
        model=cfg.model,
        managed=False,
    )
    try:
        models = await llm.fetch_models(profile)
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        hint = " Revisa la API key." if code in (401, 403) else ""
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            f"El proveedor respondió HTTP {code}.{hint}",
        ) from exc
    except Exception as exc:  # noqa: BLE001 — network/JSON errors, no key in text
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            f"No se pudo consultar el proveedor ({type(exc).__name__}).",
        ) from exc
    _log(
        "llm_remote_models_fetched",
        {"provider": provider, "count": len(models)},
    )
    return {"models": models, "provider": provider, "base_url": base_url}


@router.get("/providers")
async def llm_providers() -> dict:
    conn = db.connect()
    try:
        return llm_catalog.list_providers(conn)
    finally:
        conn.close()


@router.post("/providers")
async def llm_provider_create(payload: ProviderIn) -> dict:
    def _create() -> dict:
        conn = db.connect()
        try:
            return llm_catalog.create_provider(
                conn,
                name=payload.name,
                kind=payload.kind,
                base_url=payload.base_url,
                api_key=payload.api_key or "",
                enabled=payload.enabled,
            )
        finally:
            conn.close()

    result = await _run(_create)
    _log("llm_provider_created", {"provider": result["id"], "kind": result["kind"]})
    return result


@router.put("/providers/{provider_id}")
async def llm_provider_update(provider_id: int, payload: ProviderPatch) -> dict:
    def _update() -> dict:
        conn = db.connect()
        try:
            return llm_catalog.update_provider(
                conn,
                provider_id,
                name=payload.name,
                base_url=payload.base_url,
                api_key=(payload.api_key or None),
                clear_api_key=payload.clear_api_key,
                enabled=payload.enabled,
            )
        finally:
            conn.close()

    result = await _run(_update)
    _log("llm_provider_updated", {"provider": provider_id})
    return result


@router.delete("/providers/{provider_id}")
async def llm_provider_delete(provider_id: int) -> dict:
    def _delete() -> dict:
        conn = db.connect()
        try:
            llm_catalog.delete_provider(conn, provider_id)
        finally:
            conn.close()
        return {"ok": True}

    result = await _run(_delete)
    _log("llm_provider_deleted", {"provider": provider_id})
    return result


@router.post("/providers/{provider_id}/models")
async def llm_provider_models(provider_id: int) -> dict:
    conn = db.connect()
    try:
        provider = llm_catalog.provider_for_refresh(conn, provider_id)
    finally:
        conn.close()

    if provider["kind"] == llm_catalog.LOCAL_KIND:
        def _sync() -> dict:
            conn = db.connect()
            try:
                rows = llm_catalog.sync_local_models(conn, provider_id)
                active = llm_catalog.ensure_active(conn)
                return {"models": rows, "active": _active_summary(active)}
            finally:
                conn.close()

        result = await _run(_sync)
    else:
        profile = llm_profiles.LlmProfile(
            mode=llm_profiles.REMOTE,
            provider=provider["kind"],
            base_url=provider["base_url"],
            api_key=provider["api_key"],
            model="",
            managed=False,
        )
        try:
            names = await llm.fetch_models(profile)
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            hint = " Revisa la API key." if code in (401, 403) else ""
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY,
                f"El proveedor respondió HTTP {code}.{hint}",
            ) from exc
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY,
                f"No se pudo consultar el proveedor ({type(exc).__name__}).",
            ) from exc

        def _save() -> dict:
            conn = db.connect()
            try:
                rows = llm_catalog.replace_provider_models(conn, provider_id, names)
                active = llm_catalog.ensure_active(conn)
                return {"models": rows, "active": _active_summary(active)}
            finally:
                conn.close()

        result = await _run(_save)

    _log(
        "llm_provider_models_refreshed",
        {"provider": provider_id, "count": len(result["models"])},
    )
    return result


@router.patch("/models/{model_db_id}")
async def llm_model_visibility(model_db_id: int, payload: ModelVisibleIn) -> dict:
    def _set() -> dict:
        conn = db.connect()
        try:
            return llm_catalog.set_model_visible(conn, model_db_id, payload.visible)
        finally:
            conn.close()

    result = await _run(_set)
    _log(
        "llm_model_visibility_changed",
        {"model": model_db_id, "visible": payload.visible},
    )
    return result


@router.get("/active")
async def llm_active() -> dict:
    conn = db.connect()
    try:
        active = llm_catalog.active_model(conn)
    finally:
        conn.close()
    return {"active": _active_summary(active), "status": llm_server.status()}


@router.put("/active")
async def llm_set_active(payload: ActiveModelIn) -> dict:
    """Select one catalog model; local starts llama.cpp, remote stops it."""
    conn = db.connect()
    try:
        previous = llm_catalog.active_model(conn)
        active = llm_catalog.set_active_model(conn, payload.model_db_id)
    finally:
        conn.close()

    try:
        if active["provider_kind"] == llm_catalog.LOCAL_KIND:
            llm_server.resolve_model(active["model_id"])
            llm_server.start(wait=False)
        else:
            probe = await llm.health(
                llm_profiles.LlmProfile(
                    mode=llm_profiles.REMOTE,
                    provider=active["provider_kind"],
                    base_url=active["base_url"],
                    api_key=active["api_key"],
                    model=active["model_id"],
                    managed=False,
                )
            )
            if probe.get("status") != "ok":
                raise HTTPException(
                    status.HTTP_503_SERVICE_UNAVAILABLE,
                    f"remote model is not available ({probe.get('status')})",
                )
            llm_server.stop()
    except Exception:
        conn = db.connect()
        try:
            if previous:
                llm_catalog.set_active_model(conn, int(previous["model_db_id"]))
            else:
                llm_catalog.clear_active_model(conn)
        finally:
            conn.close()
        raise

    _log(
        "llm_active_model_changed",
        {"provider": active["provider_id"], "model": active["model_id"]},
    )
    return {
        "active": _active_summary(active),
        "status": llm_server.status(),
    }


@router.post("/mode")
async def llm_set_mode(choice: ModeChoice) -> dict:
    """Switch the active profile and make the selected engine ready.

    Local validates the GGUF and starts llama.cpp without blocking the HTTP
    request. Remote stops the managed local engine to free VRAM.
    """

    # Do not take down a working local engine for a remote profile that cannot
    # answer. This also surfaces an invalid/expired API key before the switch.
    if choice.mode == llm_profiles.REMOTE:
        probe = await llm.health(llm_profiles.profile(llm_profiles.REMOTE))
        if probe.get("status") != "ok":
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                f"remote LLM is not available ({probe.get('status')})",
            )

    def _switch() -> dict:
        if choice.mode == llm_profiles.LOCAL:
            llm_server.resolve_model()  # validate before persisting
        conn = db.connect()
        try:
            previous = llm_profiles.active_mode(conn)
            llm_profiles.set_active_mode(conn, choice.mode)
        finally:
            conn.close()
        try:
            if choice.mode == llm_profiles.LOCAL:
                llm_server.start(wait=False)
            else:
                llm_server.stop()
        except Exception:
            # A failed engine switch must not leave the panel pointing at a
            # profile that cannot serve turns.
            conn = db.connect()
            try:
                llm_profiles.set_active_mode(conn, previous)
            finally:
                conn.close()
            raise
        return llm_server.status()

    result = await _run(_switch)
    _log("llm_mode_changed", {"mode": choice.mode})
    return result


@router.post("/start")
async def llm_start(choice: ModelChoice | None = None) -> dict:
    def _start() -> dict:
        if choice and choice.model:
            # A different model gets a fresh default context.
            llm_server.reset_ctx()
        return llm_server.start(choice.model if choice else None)

    result = await _run(_start)
    _log("llm_started", {"model": result.get("model")})
    return result


@router.post("/stop")
async def llm_stop() -> dict:
    result = await _run(llm_server.stop)
    _log("llm_stopped")
    return result


@router.post("/restart")
async def llm_restart(choice: ModelChoice | None = None) -> dict:
    def _restart() -> dict:
        # A manual restart forgets the operator-tuned context.
        llm_server.reset_ctx()
        return llm_server.restart(choice.model if choice else None)

    result = await _run(_restart)
    _log("llm_restarted", {"model": result.get("model")})
    return result


@router.post("/model")
async def llm_set_model(choice: ModelChoice) -> dict:
    """Switch the active model, persisted in settings.

    If the managed server is running it restarts with the new model; otherwise
    it just records the choice (applied on the next start).
    """
    if not choice.model:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "model is required")

    def _switch() -> dict:
        llm_server.resolve_model(choice.model)  # validate it exists (raises)
        # A model change starts from the default context; a context tuned for
        # the previous model may not fit the new one.
        llm_server.reset_ctx()
        if llm_server.is_running():
            return llm_server.restart(choice.model)
        llm_server.set_active_model(choice.model)
        return llm_server.status()

    result = await _run(_switch)
    _log("llm_model_changed", {"model": choice.model})
    return result


@router.post("/ctx")
async def llm_set_ctx(choice: CtxChoice) -> dict:
    """Set the context window (tokens), persisted in settings.

    Send ``{"ctx": null}`` (or omit it) to reset to the config default.
    Validates against the active model's trained maximum, if known. Restarts the
    managed server if running so the new context takes effect.
    """
    ctx = choice.ctx
    if ctx is None:
        ctx = llm_server.config_default_ctx()

    max_ctx = llm_server.model_context_max()
    if ctx < 512:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "ctx must be >= 512")
    if max_ctx and ctx > max_ctx:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"ctx exceeds the model's max ({max_ctx} tokens)",
        )

    def _apply() -> dict:
        llm_server.set_active_ctx(ctx)
        if llm_server.is_running():
            return llm_server.restart()
        return llm_server.status()

    result = await _run(_apply)
    _log("llm_ctx_changed", {"ctx": ctx})
    return result
