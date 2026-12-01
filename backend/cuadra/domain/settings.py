"""Mutable runtime settings (key/value), editable from the dashboard.

Distinct from `config` (env-driven, fixed at boot): these values live in the DB
so the operator can change them (e.g. the active LLM model) without editing
.env or restarting the process.
"""

from datetime import datetime, timezone

LLM_MODEL_KEY = "llm.model"
LLM_CTX_KEY = "llm.ctx"
LLM_MODE_KEY = "llm.mode"
LLM_ACTIVE_MODEL_KEY = "llm.active_model_id"
LLM_CATALOG_SEEDED_KEY = "llm.catalog_seeded"
LLM_REMOTE_PROVIDER_KEY = "llm.remote.provider"
LLM_REMOTE_BASE_URL_KEY = "llm.remote.base_url"
LLM_REMOTE_MODEL_KEY = "llm.remote.model"
LLM_REMOTE_API_KEY_KEY = "llm.remote.api_key"

BROADCAST_DEFAULT_MAX_POSTS = "broadcast.default_max_posts_per_day"
BROADCAST_DEFAULT_MIN_INTERVAL = "broadcast.default_min_interval_s"
BROADCAST_DEFAULT_MAX_INTERVAL = "broadcast.default_max_interval_s"
BROADCAST_REPEAT_PASSES = "broadcast.repeat_passes"
BROADCAST_REPEAT_WINDOW_DAYS = "broadcast.repeat_window_days"
BROADCAST_PUBLISHING = "broadcast.publishing"

CATALOG_AUTOAPPLY_PRICE = "catalog.autoapply.price"
CATALOG_AUTOAPPLY_STOCK = "catalog.autoapply.stock"
CATALOG_AUTOAPPLY_SPECS = "catalog.autoapply.specs"
CATALOG_PRICE_MAX_DELTA_PCT = "catalog.price_max_delta_pct"
CATALOG_AUTOAPPLY_MIN_CONFIDENCE = "catalog.autoapply.min_confidence"

CATALOG_AUTOAPPLY_DEFAULTS = {
    CATALOG_AUTOAPPLY_PRICE: 1,
    CATALOG_AUTOAPPLY_STOCK: 1,
    CATALOG_AUTOAPPLY_SPECS: 1,
    CATALOG_PRICE_MAX_DELTA_PCT: 50,
    CATALOG_AUTOAPPLY_MIN_CONFIDENCE: 0.85,
}

BROADCAST_DEFAULTS = {
    BROADCAST_DEFAULT_MAX_POSTS: 20,
    BROADCAST_DEFAULT_MIN_INTERVAL: 300,
    BROADCAST_DEFAULT_MAX_INTERVAL: 1200,
    BROADCAST_REPEAT_PASSES: 1,
    BROADCAST_REPEAT_WINDOW_DAYS: 1,
}

# H-02: delivery wording is a business policy, not a per-product field. The
# default is deliberately neutral: never claim transport is included or free.
DELIVERY_TRANSPORT_POLICY = "delivery.transport_policy"
TRANSPORT_POLICIES = ("coordinated", "included", "not_included")
TRANSPORT_DEFAULT = "coordinated"

# `sale_followup` v2 (doc 13 §10.24). `shadow` by default: the operator sees
# the candidates in the Finance panel without messaging a real customer. `on`
# sends the reminder; `off` hides nothing but records nothing either.
SALES_FOLLOWUP_MODE = "sales.followup.mode"
SALES_FOLLOWUP_MODES = ("off", "shadow", "on")
SALES_FOLLOWUP_DEFAULT = "shadow"

# Privacy policy for the Clients panel: raw message bodies older than this are
# purged by the scheduler. The profile, sales and commissions survive.
CUSTOMER_MESSAGE_RETENTION = "customers.message_retention_days"
MESSAGE_RETENTION_DEFAULT = 180  # 6 months
MESSAGE_RETENTION_MIN = 1
MESSAGE_RETENTION_MAX = 3650


def _now() -> str:
    # Match the schema's `datetime('now')` (UTC, no offset).
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def get(conn, key: str, default: str | None = None) -> str | None:
    try:
        row = conn.execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        ).fetchone()
    except Exception:  # noqa: BLE001 — table may not exist yet (pre-migration)
        return default
    return row["value"] if row is not None else default


def set(conn, key: str, value: str | None) -> None:
    conn.execute(
        "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
        "updated_at = excluded.updated_at",
        (key, value, _now()),
    )
    conn.commit()


def all(conn) -> dict[str, str | None]:
    return {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM settings")}


def _as_int(value, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def broadcast_defaults(conn) -> dict[str, int]:
    return {
        key: _as_int(get(conn, key, str(default)), default)
        for key, default in BROADCAST_DEFAULTS.items()
    }


def broadcast_publishing_enabled(conn) -> bool:
    """Global play/pause switch for campaign publishing.

    Stored in `settings` so a pause survives restarts and power cuts. One-to-one
    conversations are never affected.
    """
    return _as_int(get(conn, BROADCAST_PUBLISHING, "1"), 1) != 0


def set_broadcast_publishing(conn, enabled: bool) -> None:
    set(conn, BROADCAST_PUBLISHING, "1" if enabled else "0")


def transport_policy(conn) -> str:
    """How replies describe delivery (H-02).

    The catalog has no transport field, so this single business policy is the
    only source of truth. An unknown stored value falls back to the neutral
    default instead of leaking a bad setting into a customer reply.
    """
    value = get(conn, DELIVERY_TRANSPORT_POLICY, TRANSPORT_DEFAULT)
    return value if value in TRANSPORT_POLICIES else TRANSPORT_DEFAULT


def set_transport_policy(conn, value: str) -> str:
    if value not in TRANSPORT_POLICIES:
        raise ValueError(f"invalid transport policy: {value}")
    set(conn, DELIVERY_TRANSPORT_POLICY, value)
    return value


def sales_followup_mode(conn) -> str:
    """Whether `sale_followup` sends nothing, only logs, or really writes.

    An unknown stored value falls back to `off`: a typo must never start
    messaging customers.
    """
    value = get(conn, SALES_FOLLOWUP_MODE, SALES_FOLLOWUP_DEFAULT)
    return value if value in SALES_FOLLOWUP_MODES else SALES_FOLLOWUP_DEFAULT


def set_sales_followup_mode(conn, value: str) -> str:
    if value not in SALES_FOLLOWUP_MODES:
        raise ValueError(f"invalid follow-up mode: {value}")
    set(conn, SALES_FOLLOWUP_MODE, value)
    return value


def message_retention_days(conn) -> int:
    """How long raw messages are kept (default six months).

    Invalid stored values fall back to the default instead of accidentally
    deleting a different amount of history.
    """
    value = _as_int(
        get(conn, CUSTOMER_MESSAGE_RETENTION, str(MESSAGE_RETENTION_DEFAULT)),
        MESSAGE_RETENTION_DEFAULT,
    )
    return min(max(value, MESSAGE_RETENTION_MIN), MESSAGE_RETENTION_MAX)


def set_message_retention_days(conn, days: int) -> int:
    days = int(days)
    if not MESSAGE_RETENTION_MIN <= days <= MESSAGE_RETENTION_MAX:
        raise ValueError(
            "message retention must be between "
            f"{MESSAGE_RETENTION_MIN} and {MESSAGE_RETENTION_MAX} days"
        )
    set(conn, CUSTOMER_MESSAGE_RETENTION, str(days))
    return days


def _as_float(value, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def catalog_autoapply(conn) -> dict:
    """Automatic-apply policy for TCP catalog updates (migration 014 keys).

    Price and stock are capped by ``catalog.price_max_delta_pct``; every
    mutation also needs ``catalog.autoapply.min_confidence``. Zone changes are
    never auto-applied and are not represented here on purpose.
    """
    defaults = CATALOG_AUTOAPPLY_DEFAULTS

    def flag(key: str) -> bool:
        raw = get(conn, key, str(defaults[key]))
        return _as_int(raw, int(defaults[key])) != 0

    return {
        "price": flag(CATALOG_AUTOAPPLY_PRICE),
        "stock": flag(CATALOG_AUTOAPPLY_STOCK),
        "specs": flag(CATALOG_AUTOAPPLY_SPECS),
        "price_max_delta_pct": _as_float(
            get(conn, CATALOG_PRICE_MAX_DELTA_PCT, str(defaults[CATALOG_PRICE_MAX_DELTA_PCT])),
            float(defaults[CATALOG_PRICE_MAX_DELTA_PCT]),
        ),
        "min_confidence": _as_float(
            get(
                conn,
                CATALOG_AUTOAPPLY_MIN_CONFIDENCE,
                str(defaults[CATALOG_AUTOAPPLY_MIN_CONFIDENCE]),
            ),
            float(defaults[CATALOG_AUTOAPPLY_MIN_CONFIDENCE]),
        ),
    }


def set_broadcast_defaults(conn, data: dict) -> dict[str, int]:
    values = broadcast_defaults(conn)
    for key in BROADCAST_DEFAULTS:
        if key in data and data[key] is not None:
            values[key] = int(data[key])
    if not 0 <= values[BROADCAST_DEFAULT_MAX_POSTS] <= 1000:
        raise ValueError("max posts per day must be between 0 and 1000")
    if not 0 <= values[BROADCAST_DEFAULT_MIN_INTERVAL] <= 604800:
        raise ValueError("min interval must be between 0 and 604800 seconds")
    if not 0 <= values[BROADCAST_DEFAULT_MAX_INTERVAL] <= 604800:
        raise ValueError("max interval must be between 0 and 604800 seconds")
    if values[BROADCAST_DEFAULT_MAX_INTERVAL] < values[BROADCAST_DEFAULT_MIN_INTERVAL]:
        raise ValueError("max interval cannot be lower than min interval")
    if not 1 <= values[BROADCAST_REPEAT_PASSES] <= 100:
        raise ValueError("repeat passes must be between 1 and 100")
    if not 1 <= values[BROADCAST_REPEAT_WINDOW_DAYS] <= 30:
        raise ValueError("repeat window days must be between 1 and 30")
    for key, value in values.items():
        set(conn, key, str(value))
    return values
