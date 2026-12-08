"""cuadra-core entrypoint — single-service runtime.

One process runs: dashboard API, job queue, broadcast scheduler and the
Telegram userbot. See cuadra_doc/01_arquitectura.md.
"""

import asyncio
import logging
from contextlib import asynccontextmanager
from logging.handlers import RotatingFileHandler

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from cuadra import config, db, instance
from cuadra.agent import worker as outbox_worker
from cuadra.ai import (
    assembler,
    handlers,
    llm_catalog,
    llm_profiles,
    llm_server,
    queue,
    retrieval,
)
from cuadra.api import (
    routes_broadcasts,
    routes_catalog,
    routes_conversations,
    routes_customers,
    routes_dashboard,
    routes_debug,
    routes_finance,
    routes_llm,
    routes_logs,
    routes_settings,
)
from cuadra.channels import telegram_user
from cuadra.domain import catalog, events
from cuadra.domain.errors import DomainError, NotFound
from cuadra.scheduler import broadcasts as scheduler_broadcasts

log = logging.getLogger("cuadra")


def _setup_logging() -> None:
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    console = logging.StreamHandler()
    console.setFormatter(fmt)
    root.addHandler(console)
    file_handler = RotatingFileHandler(
        config.LOG_FILE, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8"
    )
    file_handler.setFormatter(fmt)
    root.addHandler(file_handler)

    # F9 (prueba #2): el 90 % de cuadra.log era "Running job tick" cada 5 s.
    # Los mensajes de negocio quedaban enterrados. Los errores siguen saliendo.
    for noisy in ("apscheduler", "httpx", "telethon.network"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def _warn_suppliers_without_peer() -> None:
    """Surface TCPs that still depend on a mutable `@usuario` (see 10.22)."""
    conn = db.connect()
    try:
        pending = catalog.list_suppliers_missing_peer(conn)
        if not pending:
            return
        log.warning(
            "suppliers without a numeric Telegram id: %s",
            ", ".join(f"#{s['id']} {s['name']}" for s in pending),
        )
        events.log(
            conn,
            "system",
            "suppliers_missing_peer",
            entity="suppliers",
            details={"supplier_ids": [s["id"] for s in pending]},
        )
    except Exception:  # noqa: BLE001 - an alert must never block startup
        log.exception("could not check suppliers without a Telegram peer")
    finally:
        conn.close()


def _require_integrity(conn) -> None:
    """Fail closed before touching a corrupt database (INF-03)."""
    if not db.integrity_ok(conn):
        log.critical("DATABASE INTEGRITY FAILURE — check backups (01 §7.1)")
        raise RuntimeError(
            "database integrity check failed; restore a backup before starting Cuadra"
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    config.ensure_dirs()
    _setup_logging()

    # One core per machine: two would both poll Telegram and steal updates.
    lock = instance.acquire()
    log.info("core lock acquired (pid %s, %s)", lock["pid"], lock["file"])

    conn = db.connect()
    try:
        # INF-03: never migrate or write on a corrupt database. A restart after
        # restoring a backup is the only safe path.
        _require_integrity(conn)
        applied = db.apply_migrations(conn)
        if applied:
            log.info("migrations applied: %s", ", ".join(applied))
        llm_profiles.ensure_mode(conn)
        llm_catalog.ensure_defaults(conn)
    finally:
        conn.close()

    recovered = queue.requeue_in_progress()
    if recovered:
        log.warning("requeued %s job(s) interrupted by the last shutdown", recovered)
    recovered_turns = assembler.recover_open()
    if recovered_turns:
        log.warning("re-armed %s abandoned customer turn(s)", recovered_turns)
    handlers.register()
    _warn_suppliers_without_peer()
    # Start the channel before the queue: startup recovery may enqueue a sale
    # dispatch, and it must not run while the userbot is still disconnected.
    await telegram_user.start()
    rearmed = handlers.recover_pending_dispatches()
    if rearmed:
        log.warning("re-armed %s pending sale dispatch(es)", rearmed)
    queue.start()
    # If the embedding model is vendored and some products lack a vector, queue
    # one low-priority reindex. Without the model this is skipped and search
    # stays on FTS5 + fuzzy (never downloads at startup).
    try:
        if retrieval.embeddings_available() and retrieval.needs_reindex():
            queue.enqueue(
                "reindex_all_products", {}, priority=config.PRIORITY_MAINTENANCE
            )
            log.info("queued initial product embedding reindex")
    except Exception:  # noqa: BLE001 - retrieval must never block startup
        log.exception("could not queue the initial product reindex")
    scheduler_broadcasts.start()
    outbox_task = None
    if config.AGENT_V2_WORKER_ENABLED:
        outbox_task = asyncio.create_task(
            outbox_worker.run_forever(
                db.connect,
                send_factory=outbox_worker.telegram_sender,
                interval_s=config.AGENT_V2_WORKER_INTERVAL_S,
            )
        )
        log.info("v2 outbox worker started")

    # Bring up the local llama.cpp server in the background only when the local
    # profile is active. A remote profile must not consume VRAM.
    llm_task = None
    if (
        config.LLM_MANAGE
        and config.LLM_AUTOSTART
        and llm_profiles.active_mode() == llm_profiles.LOCAL
    ):
        llm_task = asyncio.create_task(asyncio.to_thread(llm_server.ensure_running))

    log.info(
        "cuadra-core ready (debug=%s, pin=%s, llm=%s/%s)",
        config.DEBUG,
        "yes" if config.PIN else "no",
        llm_profiles.active_mode(),
        llm_profiles.profile().model,
    )

    yield

    if llm_task is not None and not llm_task.done():
        llm_task.cancel()
    if outbox_task is not None:
        outbox_task.cancel()
        await asyncio.gather(outbox_task, return_exceptions=True)
    await telegram_user.stop()
    scheduler_broadcasts.stop()
    await queue.stop()
    await asyncio.to_thread(llm_server.stop)
    instance.release()
    log.info("cuadra-core stopped")


app = FastAPI(title="Cuadra Core", lifespan=lifespan)


@app.middleware("http")
async def _api_no_store(request, call_next):
    """Las respuestas de /api nunca se cachean en el navegador.

    Antes, cuando una ruta /api todavía no existía, el fallback del SPA
    devolvía index.html con 200 y el navegador lo guardaba en caché: al
    agregar el endpoint el dashboard seguía recibiendo HTML y fallaba con
    "Unexpected token '<'".
    """
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


app.include_router(routes_dashboard.router)
app.include_router(routes_conversations.router)
app.include_router(routes_customers.router)
app.include_router(routes_catalog.router)
app.include_router(routes_broadcasts.router)
app.include_router(routes_finance.router)
app.include_router(routes_settings.router)
app.include_router(routes_llm.router)
app.include_router(routes_logs.router)
app.include_router(routes_debug.router)

# Product images: /media/fotos/<product>/<image>. Only that subtree is public;
# the rest of DATA_DIR (Telegram session, SQLite DB, backups, logs, audios)
# must never be reachable over HTTP.
_media_dir = config.DATA_DIR / "fotos"
_media_dir.mkdir(parents=True, exist_ok=True)
app.mount("/media/fotos", StaticFiles(directory=_media_dir), name="media")


@app.get("/media/{path:path}", include_in_schema=False)
async def media_not_found(path: str):
    """Anything outside /media/fotos is not public, even if it exists."""
    return JSONResponse({"detail": "not found"}, status_code=404)



@app.get("/", include_in_schema=False)
@app.get("/{path:path}", include_in_schema=False)
async def spa(path: str = ""):
    """Serve the built dashboard (SPA). Unknown paths fall back to index.html.

    /api and /media are matched by their own routes/mounts first, so only
    client-side routes reach here.
    """
    # Un endpoint /api inexistente debe fallar como JSON 404, nunca devolver
    # HTML: si devolvemos index.html el dashboard lo intenta parsear como JSON
    # y el error real ("ruta no encontrada") queda oculto.
    if path == "api" or path.startswith("api/"):
        return JSONResponse({"detail": f"unknown endpoint /{path}"}, status_code=404)
    index = config.WEB_DIR / "index.html"
    if not index.exists():
        return JSONResponse(
            {"detail": "dashboard not built (run build_dashboard.ps1)"},
            status_code=503,
        )
    candidate = (config.WEB_DIR / path).resolve()
    if path and candidate.is_file() and config.WEB_DIR.resolve() in candidate.parents:
        # Vite emite nombres con hash para los assets: se pueden cachear para
        # siempre. El resto (logo) debe revalidar.
        if path.startswith("assets/"):
            headers = {"Cache-Control": "public, max-age=31536000, immutable"}
        else:
            headers = {"Cache-Control": "no-cache"}
        return FileResponse(candidate, headers=headers)
    # index.html siempre debe revalidarse: si el navegador guarda una copia
    # vieja, apunta a assets que el build nuevo ya borró y el dashboard queda en
    # blanco.
    return FileResponse(index, headers={"Cache-Control": "no-cache"})


@app.exception_handler(DomainError)
async def _domain_error_handler(request, exc: DomainError):
    code = 404 if isinstance(exc, NotFound) else 400
    return JSONResponse({"detail": str(exc)}, status_code=code)

