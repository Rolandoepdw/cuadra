-- 027: v2 foundation state.
--
-- Additive on purpose: v1 can keep writing its domain tables while v2 builds
-- the event ledger, projections, deals, decisions, model attempts and outbox.
-- The ledger is the only writer of conversational state; all projections are
-- rebuildable from it.

CREATE TABLE IF NOT EXISTS deals (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id   INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    product_id    INTEGER REFERENCES products(id) ON DELETE SET NULL,
    quantity      INTEGER NOT NULL DEFAULT 1 CHECK (quantity > 0),
    stage         TEXT NOT NULL DEFAULT 'DISCOVERY',
    status        TEXT NOT NULL DEFAULT 'OPEN'
                  CHECK (status IN ('OPEN', 'WON', 'LOST', 'CANCELLED', 'HANDOFF')),
    channel_focus TEXT,
    context_json  TEXT,
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS conversation_events (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    deal_id         INTEGER REFERENCES deals(id) ON DELETE SET NULL,
    type            TEXT NOT NULL,
    payload_json    TEXT NOT NULL DEFAULT '{}',
    actor           TEXT NOT NULL,
    trace_id        TEXT,
    schema_version  INTEGER NOT NULL DEFAULT 1,
    idempotency_key TEXT UNIQUE,
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS conversation_state (
    conversation_id   INTEGER PRIMARY KEY REFERENCES conversations(id) ON DELETE CASCADE,
    deal_id           INTEGER REFERENCES deals(id) ON DELETE SET NULL,
    mode              TEXT NOT NULL DEFAULT 'DISCOVERY',
    stage             TEXT NOT NULL DEFAULT 'OPEN',
    focus_product_id  INTEGER REFERENCES products(id) ON DELETE SET NULL,
    pending_offer_json TEXT,
    facts_json        TEXT,
    state_version     INTEGER NOT NULL DEFAULT 1,
    updated_at        TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS turn_decisions (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    turn_id           INTEGER REFERENCES turns(id) ON DELETE SET NULL,
    conversation_id   INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    deal_id           INTEGER REFERENCES deals(id) ON DELETE SET NULL,
    trace_id          TEXT,
    mode              TEXT,
    before_state_json TEXT,
    after_state_json  TEXT,
    proposed_move     TEXT,
    chosen_move       TEXT,
    vetoed            INTEGER NOT NULL DEFAULT 0,
    prompt_hash       TEXT,
    model             TEXT,
    provider          TEXT,
    attempt           INTEGER NOT NULL DEFAULT 1,
    cost              REAL,
    created_at        TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS llm_attempts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    turn_id         INTEGER REFERENCES turns(id) ON DELETE SET NULL,
    conversation_id INTEGER REFERENCES conversations(id) ON DELETE SET NULL,
    provider_id     INTEGER REFERENCES llm_providers(id) ON DELETE SET NULL,
    provider        TEXT,
    model_id        TEXT,
    attempt         INTEGER NOT NULL DEFAULT 1,
    priority        INTEGER,
    ok              INTEGER NOT NULL DEFAULT 0,
    error           TEXT,
    latency_ms      INTEGER,
    prompt_tokens   INTEGER,
    output_tokens   INTEGER,
    cost            REAL,
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS llm_usage (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    day             TEXT NOT NULL,
    conversation_id INTEGER REFERENCES conversations(id) ON DELETE SET NULL,
    deal_id         INTEGER REFERENCES deals(id) ON DELETE SET NULL,
    provider_id     INTEGER REFERENCES llm_providers(id) ON DELETE SET NULL,
    provider        TEXT,
    model_id        TEXT,
    prompt_tokens   INTEGER NOT NULL DEFAULT 0,
    output_tokens   INTEGER NOT NULL DEFAULT 0,
    calls           INTEGER NOT NULL DEFAULT 0,
    cost            REAL NOT NULL DEFAULT 0,
    updated_at      TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (day, conversation_id, provider_id, model_id)
);

CREATE TABLE IF NOT EXISTS alerts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    kind            TEXT NOT NULL,
    severity        TEXT NOT NULL DEFAULT 'warning'
                    CHECK (severity IN ('info', 'warning', 'critical')),
    status          TEXT NOT NULL DEFAULT 'NEW'
                    CHECK (status IN ('NEW', 'ACK', 'RESOLVED')),
    entity          TEXT,
    entity_id       INTEGER,
    title           TEXT NOT NULL,
    details_json    TEXT,
    dedupe_key      TEXT UNIQUE,
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    acknowledged_at TEXT,
    resolved_at     TEXT
);

CREATE TABLE IF NOT EXISTS channel_threads (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    channel         TEXT NOT NULL,
    account_id      TEXT NOT NULL,
    thread_id       TEXT NOT NULL,
    customer_id     INTEGER REFERENCES customers(id) ON DELETE CASCADE,
    conversation_id INTEGER REFERENCES conversations(id) ON DELETE SET NULL,
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at      TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (channel, account_id, thread_id)
);

CREATE TABLE IF NOT EXISTS outbox (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id     INTEGER REFERENCES conversations(id) ON DELETE CASCADE,
    channel             TEXT NOT NULL,
    account_id          TEXT,
    thread_id           TEXT,
    kind                TEXT NOT NULL,
    payload_json        TEXT NOT NULL,
    idempotency_key     TEXT NOT NULL UNIQUE,
    status              TEXT NOT NULL DEFAULT 'PENDING'
                        CHECK (status IN ('PENDING', 'SENDING', 'SENT', 'FAILED', 'CANCELLED')),
    attempts            INTEGER NOT NULL DEFAULT 0,
    max_attempts        INTEGER NOT NULL DEFAULT 3,
    next_attempt_at     TEXT,
    provider_message_id TEXT,
    last_error          TEXT,
    created_at          TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at          TEXT NOT NULL DEFAULT (datetime('now')),
    sent_at             TEXT
);

CREATE TABLE IF NOT EXISTS feature_flags (
    key          TEXT PRIMARY KEY,
    enabled      INTEGER NOT NULL DEFAULT 0,
    cohort       TEXT,
    payload_json TEXT,
    updated_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS customer_ci (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    value       TEXT NOT NULL,
    normalized  TEXT NOT NULL,
    verified    INTEGER NOT NULL DEFAULT 0,
    source      TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at  TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (customer_id, normalized)
);

CREATE TABLE IF NOT EXISTS customer_merge_candidates (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    source_customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    target_customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    reason             TEXT NOT NULL,
    status             TEXT NOT NULL DEFAULT 'OPEN'
                       CHECK (status IN ('OPEN', 'APPROVED', 'REJECTED', 'MERGED')),
    evidence_json      TEXT,
    created_at         TEXT NOT NULL DEFAULT (datetime('now')),
    resolved_at        TEXT,
    CHECK (source_customer_id <> target_customer_id),
    UNIQUE (source_customer_id, target_customer_id)
);

CREATE INDEX IF NOT EXISTS idx_conversation_events_conversation
    ON conversation_events (conversation_id, id);
CREATE INDEX IF NOT EXISTS idx_conversation_events_deal
    ON conversation_events (deal_id, id);
CREATE INDEX IF NOT EXISTS idx_deals_customer_status
    ON deals (customer_id, status);
CREATE INDEX IF NOT EXISTS idx_turn_decisions_conversation
    ON turn_decisions (conversation_id, id);
CREATE INDEX IF NOT EXISTS idx_llm_attempts_conversation
    ON llm_attempts (conversation_id, created_at);
CREATE INDEX IF NOT EXISTS idx_llm_usage_day
    ON llm_usage (day, provider_id, model_id);
CREATE INDEX IF NOT EXISTS idx_alerts_status_severity
    ON alerts (status, severity, created_at);
CREATE INDEX IF NOT EXISTS idx_channel_threads_customer
    ON channel_threads (customer_id, conversation_id);
CREATE INDEX IF NOT EXISTS idx_outbox_status_next
    ON outbox (status, next_attempt_at, id);
CREATE INDEX IF NOT EXISTS idx_customer_ci_normalized
    ON customer_ci (normalized, verified);
CREATE INDEX IF NOT EXISTS idx_merge_candidates_status
    ON customer_merge_candidates (status, created_at);
