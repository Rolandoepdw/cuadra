-- 026: provider/model catalog for the standard model selector.
--
-- One provider row owns its credentials and a list of models. `visibility`
-- (visible) is an operator preference; `available` tracks whether the provider
-- or the filesystem still exposes the model. The active model is a setting that
-- points to `llm_models.id`, so selecting a model is a single decision.

CREATE TABLE IF NOT EXISTS llm_providers (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    kind        TEXT NOT NULL CHECK (kind IN ('openai', 'ollama', 'local')),
    base_url    TEXT NOT NULL DEFAULT '',
    api_key     TEXT NOT NULL DEFAULT '',
    enabled     INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS llm_models (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    provider_id   INTEGER NOT NULL REFERENCES llm_providers(id) ON DELETE CASCADE,
    model_id      TEXT NOT NULL,
    display_name  TEXT NOT NULL DEFAULT '',
    visible       INTEGER NOT NULL DEFAULT 1,
    available     INTEGER NOT NULL DEFAULT 1,
    metadata_json TEXT,
    last_seen_at  TEXT,
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at    TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (provider_id, model_id)
);

CREATE INDEX IF NOT EXISTS idx_llm_models_provider
    ON llm_models (provider_id, visible, available);

CREATE INDEX IF NOT EXISTS idx_llm_models_lookup
    ON llm_models (model_id);
