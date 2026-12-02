"""Runtime configuration for cuadra-core.

All values have operational defaults and can be overridden via environment
variables. Versions: always latest stable of each dependency (no pins).
"""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent  # backend/


def _load_env_file() -> None:
    """Load backend/.env (if present) into os.environ without overwriting.

    Keeps secrets (Telegram token, API keys) out of the shell history and out
    of git. Real environment variables always win.
    """
    env_path = BASE_DIR / ".env"
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


# Capture a real process-level override before .env is loaded. This lets
# `start_cuadra.ps1 -LocalLlm` force a profile for one run without rewriting the
# operator's persisted choice in the dashboard.
_PROCESS_LLM_MODE = os.environ.get("CUADRA_LLM_MODE", "").strip().lower()

_load_env_file()

DATA_DIR = Path(os.environ.get("CUADRA_DATA_DIR", BASE_DIR / "data"))
DB_PATH = DATA_DIR / "cuadra.db"
PHOTOS_DIR = DATA_DIR / "fotos"
AUDIOS_DIR = DATA_DIR / "audios"
IMAGES_DIR = DATA_DIR / "images"
LOGS_DIR = DATA_DIR / "logs"
LOG_FILE = LOGS_DIR / "cuadra.log"
LOCK_FILE = DATA_DIR / "cuadra.lock"
MIGRATIONS_DIR = BASE_DIR / "migrations"

# Built dashboard (Vite output). Served as a static SPA at "/" when present.
WEB_DIR = Path(
    os.environ.get("CUADRA_WEB_DIR", BASE_DIR / "cuadra" / "web_dashboard")
)

# Dashboard: shared PIN on the LAN. Empty = disabled (development only).
PIN = os.environ.get("CUADRA_PIN", "0000")

# Development mode: enables debug endpoints (POST /api/debug/mensaje, etc.)
# A-02: fail closed. A production install that forgets the variable must not
# expose turn injection and audio upload just because of a permissive default.
DEBUG = os.environ.get("CUADRA_DEBUG", "0") == "1"

# Service port (dashboard API + static files + Phase 2 webhooks)
PORT = int(os.environ.get("CUADRA_PORT", "8321"))

# Telegram userbot (Telethon): the only conversational channel. Requires
# api_id/api_hash from https://my.telegram.org and a session created once with
# scripts/telegram_login.py. Empty => disabled.
TELETHON_API_ID = int(os.environ.get("CUADRA_TELETHON_API_ID", "0") or 0)
TELETHON_API_HASH = os.environ.get("CUADRA_TELETHON_API_HASH", "")
TELETHON_PHONE = os.environ.get("CUADRA_TELETHON_PHONE", "")
TELETHON_SESSION = Path(
    os.environ.get("CUADRA_TELETHON_SESSION", DATA_DIR / "telegram_user")
)

# Userbot anti-flood safety. Telegram rate limits are per account: after a
# FloodWait every userbot action must wait, not just the failing job.
USERBOT_MIN_SEND_GAP_S = float(os.environ.get("CUADRA_USERBOT_MIN_SEND_GAP_S", "1.5"))
TELEGRAM_PEER_FLOOD_COOLDOWN_S = float(
    os.environ.get("CUADRA_TELEGRAM_PEER_FLOOD_COOLDOWN_S", "3600")
)

# Token bucket for userbot pacing (replaces the fixed 8s gap for 1:1 chats).
# Capacity = burst of messages allowed without waiting; refill = seconds per
# token. Hard caps: max messages per minute and per hour to stay under ban
# risk. A broadcast group post uses the group's own min_interval instead.
USERBOT_TOKEN_BUCKET_CAPACITY = int(
    os.environ.get("CUADRA_USERBOT_TOKEN_BUCKET_CAPACITY", "4")
)
USERBOT_TOKEN_BUCKET_REFILL_S = float(
    os.environ.get("CUADRA_USERBOT_TOKEN_BUCKET_REFILL_S", "1.5")
)
USERBOT_MAX_MSG_PER_MIN = int(os.environ.get("CUADRA_USERBOT_MAX_MSG_PER_MIN", "20"))
USERBOT_MAX_MSG_PER_HOUR = int(os.environ.get("CUADRA_USERBOT_MAX_MSG_PER_HOUR", "300"))

# Per-chat floor: minimum seconds between two messages to the same chat.
PER_CHAT_MIN_GAP_S = float(os.environ.get("CUADRA_PER_CHAT_MIN_GAP_S", "1.0"))

# Job queue workers (how many jobs run in parallel). LLM calls remain
# serialised behind an in-process semaphore while llama.cpp runs -np 1.
QUEUE_WORKERS = int(os.environ.get("CUADRA_QUEUE_WORKERS", "4"))

# LLM transport. "openai" = any OpenAI-compatible endpoint (Cuadra's own
# llama.cpp server by default, also LM Studio/vLLM); "ollama" = native /api/chat.
# For "openai" the base URL ends in /v1; for "ollama" it is the server root.
LLM_PROVIDER = os.environ.get("CUADRA_LLM_PROVIDER", "openai").strip().lower()
LLM_BASE_URL = os.environ.get(
    "CUADRA_LLM_BASE_URL",
    "http://127.0.0.1:11434" if LLM_PROVIDER == "ollama" else "http://127.0.0.1:8080/v1",
).rstrip("/")
LLM_API_KEY = os.environ.get("CUADRA_LLM_API_KEY", "")
# OpenCode Go requires a stable per-conversation session header; other
# OpenAI-compatible providers ignore it.
LLM_SESSION_ID = os.environ.get("CUADRA_LLM_SESSION_ID", "cuadra-core")
LLM_MODEL = os.environ.get("CUADRA_LLM_MODEL", "Bonsai-8B-Q1_0.gguf")
LLM_TIMEOUT_S = float(os.environ.get("CUADRA_LLM_TIMEOUT_S", "120"))
LLM_TEMPERATURE = float(os.environ.get("CUADRA_LLM_TEMPERATURE", "0.4"))

# Active profile. The dashboard persists `llm.mode`; a real process env var
# (for example `start_cuadra.ps1 -LocalLlm`) forces it for that run only.
LLM_MODE_ENV = (
    _PROCESS_LLM_MODE if _PROCESS_LLM_MODE in ("remote", "local") else ""
)
LLM_MODE_DEFAULT = os.environ.get("CUADRA_LLM_MODE", "remote").strip().lower()
if LLM_MODE_DEFAULT not in ("remote", "local"):
    LLM_MODE_DEFAULT = "remote"

# Managed local llama.cpp server (see cuadra/ai/llm_server.py). When enabled,
# Cuadra starts/stops its own server so the bot needs no external LLM app.
LLM_MANAGE = os.environ.get("CUADRA_LLM_MANAGE", "1") == "1"
LLM_AUTOSTART = os.environ.get("CUADRA_LLM_AUTOSTART", "1") == "1"
LLM_BIN = Path(
    os.environ.get("CUADRA_LLM_BIN", BASE_DIR / "tools" / "llamacpp" / "llama-server.exe")
)
LLM_MODELS_DIR = Path(os.environ.get("CUADRA_LLM_MODELS_DIR", BASE_DIR / "models"))
LLM_MODEL_PATH = os.environ.get("CUADRA_LLM_MODEL_PATH", "")
LLM_HOST = os.environ.get("CUADRA_LLM_HOST", "127.0.0.1")
LLM_PORT = int(os.environ.get("CUADRA_LLM_PORT", "8080"))
LLM_GPU_LAYERS = int(os.environ.get("CUADRA_LLM_GPU_LAYERS", "99"))
LLM_CTX = int(os.environ.get("CUADRA_LLM_CTX", "16384"))
LLM_EXTRA_ARGS = os.environ.get("CUADRA_LLM_EXTRA_ARGS", "")
# Local profile. It is deliberately separate from the remote LLM_* values so a
# running core can switch between both without restarting.
LLM_LOCAL_BASE_URL = os.environ.get(
    "CUADRA_LLM_LOCAL_BASE_URL", f"http://{LLM_HOST}:{LLM_PORT}/v1"
).rstrip("/")
LLM_LOCAL_API_KEY = os.environ.get("CUADRA_LLM_LOCAL_API_KEY", "")
LLM_LOCAL_MODEL = os.environ.get("CUADRA_LLM_LOCAL_MODEL", "")
LLM_PID_FILE = DATA_DIR / "llm_server.pid"
LLM_LOG_FILE = LOGS_DIR / "llm.log"

# Prompt budget (doc 01 §5): derived from the context window and validated
# against the explicit cap. Generation and safety margins are configurable.
# `LLM_CTX` is the hard window the model server allocates (VRAM-bound). The
# prompt budget is a separate, softer cap: it only decides how much of that
# window the agent fills. Measured on the 4 GB laptop: 16K ctx uses ~256 MiB of
# KV cache and leaves ~227 MiB free; a cold ~10.8K-token prompt prefills in
# ~7.7 s. The soft cap is only reached by long conversations, so normal turns
# stay fast. A remote/larger model only needs CUADRA_LLM_CTX and this budget
# raised; the agent logic must not assume 4 GB.
LLM_MAX_PROMPT_TOKENS = int(os.environ.get("CUADRA_LLM_MAX_PROMPT_TOKENS", "12000"))
LLM_MAX_OUTPUT_TOKENS = int(os.environ.get("CUADRA_LLM_MAX_OUTPUT_TOKENS", "600"))
LLM_CONTEXT_SAFETY_TOKENS = int(
    os.environ.get("CUADRA_LLM_CONTEXT_SAFETY_TOKENS", "400")
)
# Prueba #4: 12 mensajes (~6 turnos) dejaban fuera el producto y los detalles
# que el cliente ya había mencionado. Con el presupuesto de 12000 tokens caben
# ~50 mensajes (~25 turnos) y el recorte por presupuesto sigue actuando si la
# conversación es más larga.
HISTORY_WINDOW = int(os.environ.get("CUADRA_HISTORY_WINDOW", "50"))
SUMMARY_EVERY = int(os.environ.get("CUADRA_SUMMARY_EVERY", "10"))

# NLU is a classification task, not composition: a short window keeps the
# prompt focused and the per-turn latency low. C-10 measured 3 vs 6: 6 recovered
# one product-reference follow-up with no accuracy or latency regression, so it
# is the default; 50 is deliberately never used here.
NLU_HISTORY_MESSAGES = int(os.environ.get("CUADRA_NLU_HISTORY_MESSAGES", "6"))

# Memory/retrieval (doc 01 §3-4). Embeddings are optional: when `fastembed` or
# the vendored model is missing, retrieval degrades to FTS5 + fuzzy and the
# service still boots. The model is never downloaded at startup.
EMBEDDING_MODEL = os.environ.get(
    "CUADRA_EMBEDDING_MODEL",
    "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
)
EMBEDDING_CACHE_DIR = Path(
    os.environ.get("CUADRA_FASTEMBED_DIR", BASE_DIR / "models" / "fastembed")
)
EMBEDDING_THREADS = int(os.environ.get("CUADRA_EMBEDDING_THREADS", "4"))
RETRIEVAL_CANDIDATES = int(os.environ.get("CUADRA_RETRIEVAL_CANDIDATES", "20"))
RETRIEVAL_TOP_K = int(os.environ.get("CUADRA_RETRIEVAL_TOP_K", "4"))
RRF_K = int(os.environ.get("CUADRA_RRF_K", "60"))
# Cosine floor for the semantic layer. Without it a completely unrelated query
# ("nevera") returns the closest product anyway ("Pan con Croqueta" at 0.13).
RETRIEVAL_MIN_SEMANTIC_SCORE = float(
    os.environ.get("CUADRA_RETRIEVAL_MIN_SEMANTIC_SCORE", "0.40")
)

# Conversations without messages for this many hours are closed by the daily
# scheduler; a returning customer gets a fresh conversation (profile survives).
CONVERSATION_IDLE_HOURS = float(
    os.environ.get("CUADRA_CONVERSATION_IDLE_HOURS", "72")
)

# Turn assembly: one reply per burst. The debounce is re-armed by every new
# message; max_wait prevents an endless wait while the customer keeps typing.
# Kept low for speed; the gap/token-bucket below is the anti-ban control.
TURN_DEBOUNCE_S = float(os.environ.get("CUADRA_TURN_DEBOUNCE_S", "0.8"))
TURN_MAX_WAIT_S = float(os.environ.get("CUADRA_TURN_MAX_WAIT_S", "2.5"))

# Agent turn lifecycle (doc 14 §6, doc 15 L3.0). The watchdog detects a hung
# turn; it is NOT a latency budget. 0 disables it.
AGENT_TURN_WATCHDOG_S = float(
    os.environ.get("CUADRA_AGENT_TURN_WATCHDOG_S", "180")
)
# Tool contract: `off` keeps the deterministic route in charge.
AGENT_TOOLS_MODE = os.environ.get("CUADRA_AGENT_TOOLS_MODE", "off").strip().lower()
# Per-domain gate (doc 15 §5): catalog reads are deterministic in L3.1; the
# key only controls whether the model may propose them in L3.6.
AGENT_TOOLS_CATALOG_MODE = os.environ.get(
    "CUADRA_AGENT_TOOLS_CATALOG_MODE", "off"
).strip().lower()
AGENT_TOOLS_SALES_MODE = os.environ.get(
    "CUADRA_AGENT_TOOLS_SALES_MODE", "off"
).strip().lower()
AGENT_TOOLS_MEMORY_MODE = os.environ.get(
    "CUADRA_AGENT_TOOLS_MEMORY_MODE", "off"
).strip().lower()
AGENT_TOOLS_ESCALATIONS_MODE = os.environ.get(
    "CUADRA_AGENT_TOOLS_ESCALATIONS_MODE", "off"
).strip().lower()
AGENT_GROUNDING_MODE = os.environ.get(
    "CUADRA_AGENT_GROUNDING_MODE", "shadow"
).strip().lower()
# A local read that takes longer than this is a bug, not a slow customer.
AGENT_TOOL_TIMEOUT_S = float(
    os.environ.get("CUADRA_AGENT_TOOL_TIMEOUT_S", "5")
)
# v2 model gateway: one deadline for the whole ordered list, not per model.
AGENT_LLM_DEADLINE_S = float(
    os.environ.get("CUADRA_AGENT_LLM_DEADLINE_S", "60")
)
# Conversation engine. v1 is the rollback default; switch globally with
# CUADRA_AGENT_ENGINE=v2 or per conversation through the settings/context key.
AGENT_ENGINE = os.environ.get("CUADRA_AGENT_ENGINE", "v1").strip().lower()
if AGENT_ENGINE not in ("v1", "v2"):
    AGENT_ENGINE = "v1"

# v2 outbox delivery. Disable only for diagnostics; an empty outbox is inert.
AGENT_V2_WORKER_ENABLED = (
    os.environ.get("CUADRA_AGENT_V2_WORKER_ENABLED", "1") == "1"
)
AGENT_V2_WORKER_INTERVAL_S = float(
    os.environ.get("CUADRA_AGENT_V2_WORKER_INTERVAL_S", "1.0")
)

# Whisper (speech-to-text). Empty language = auto-detect ("es" in production).
WHISPER_MODEL = os.environ.get("CUADRA_WHISPER_MODEL", "small")
WHISPER_THREADS = int(os.environ.get("CUADRA_WHISPER_THREADS", "4"))
WHISPER_LANGUAGE = os.environ.get("CUADRA_WHISPER_LANGUAGE", "")

# Job queue backoff / priorities (lower number runs first)
QUEUE_BACKOFF_BASE_S = float(os.environ.get("CUADRA_QUEUE_BACKOFF_BASE_S", "5"))
QUEUE_BACKOFF_MAX_S = float(os.environ.get("CUADRA_QUEUE_BACKOFF_MAX_S", "300"))
# Rate limits are not ordinary failures: park the job for the time Telegram
# asks for, do not consume attempts, and give up only after repeated hits.
QUEUE_RATE_LIMIT_MAX_WAIT_S = float(
    os.environ.get("CUADRA_QUEUE_RATE_LIMIT_MAX_WAIT_S", "86400")
)
QUEUE_RATE_LIMIT_MAX_HITS = int(os.environ.get("CUADRA_QUEUE_RATE_LIMIT_MAX_HITS", "20"))
QUEUE_RATE_LIMIT_JITTER_S = float(
    os.environ.get("CUADRA_QUEUE_RATE_LIMIT_JITTER_S", "30")
)
PRIORITY_CUSTOMER = 10
PRIORITY_TCP = 50
PRIORITY_BROADCAST = 100
PRIORITY_MAINTENANCE = 200

# Broadcast scheduler (Hito 7): how often due campaigns are dispatched.
BROADCAST_TICK_S = int(os.environ.get("CUADRA_BROADCAST_TICK_S", "5"))

# Persona / human-like delays (seconds). Set to 0: no simulated typing delay.
# Anti-ban is handled by the token bucket below, not by cosmetic sleeps.
TYPING_DELAY_MIN = float(os.environ.get("CUADRA_TYPING_DELAY_MIN", "0"))
TYPING_DELAY_MAX = float(os.environ.get("CUADRA_TYPING_DELAY_MAX", "0"))

# Simulated business hours (America/Havana). Outside them the bot answers at
# the same speed as inside hours — no artificial slowdown (doc 03 §Persona).
BUSINESS_START_HOUR = int(os.environ.get("CUADRA_BUSINESS_START_HOUR", "8"))
BUSINESS_END_HOUR = int(os.environ.get("CUADRA_BUSINESS_END_HOUR", "21"))
OUT_OF_HOURS_DELAY_MIN = float(os.environ.get("CUADRA_OUT_OF_HOURS_DELAY_MIN", "0"))
OUT_OF_HOURS_DELAY_MAX = float(os.environ.get("CUADRA_OUT_OF_HOURS_DELAY_MAX", "0"))

# TCP escalation
ESCALATION_TIMEOUT_MIN = int(os.environ.get("CUADRA_ESCALATION_TIMEOUT_MIN", "30"))
ESCALATION_MAX_RETRIES = int(os.environ.get("CUADRA_ESCALATION_MAX_RETRIES", "1"))

# Execution tracing: record input/output of critical methods to debug failures
# without guessing. Levels: OFF, ERROR (only failures), SAMPLE (10% successes +
# 100% failures), ALL (everything).
#
# Default is ALL so the dashboard "Trazas" panel is useful out of the box; a
# production deployment can set CUADRA_TRACE_LEVEL=ERROR (or OFF) to keep the
# volume down.
CUADRA_TRACE_LEVEL = os.environ.get("CUADRA_TRACE_LEVEL", "ALL").upper()
CUADRA_TRACE_SAMPLE_RATE = float(os.environ.get("CUADRA_TRACE_SAMPLE_RATE", "0.1"))
CUADRA_TRACE_LOG_FILE = Path(
    os.environ.get("CUADRA_TRACE_LOG_FILE", LOGS_DIR / "traces.log")
)
CUADRA_TRACE_MAX_FILES = int(os.environ.get("CUADRA_TRACE_MAX_FILES", "10"))
CUADRA_TRACE_MAX_BYTES = int(os.environ.get("CUADRA_TRACE_MAX_BYTES", "52428800"))  # 50 MB
CUADRA_TRACE_MASK_PII = os.environ.get("CUADRA_TRACE_MASK_PII", "1") == "1"

# A-13: cap debug audio uploads (15 MiB by default) so a dev endpoint cannot
# exhaust the disk or block the event loop.
DEBUG_AUDIO_MAX_BYTES = int(
    os.environ.get("CUADRA_DEBUG_AUDIO_MAX_BYTES", str(15 * 1024 * 1024))
)


def ensure_dirs() -> None:
    for d in (
        DATA_DIR,
        PHOTOS_DIR,
        AUDIOS_DIR,
        IMAGES_DIR,
        LOGS_DIR,
        LLM_MODELS_DIR,
        EMBEDDING_CACHE_DIR,
    ):
        d.mkdir(parents=True, exist_ok=True)

