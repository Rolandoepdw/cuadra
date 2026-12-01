-- 029: ordered v2 model list.
--
-- v1 keeps one active model. v2 tries the visible/available models in order,
-- with the operator's pinned model first. Priority is a plain integer (lower
-- runs first) so the dashboard can reorder without changing existing rows.

ALTER TABLE llm_models ADD COLUMN priority INTEGER NOT NULL DEFAULT 100;
ALTER TABLE llm_models ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0;

CREATE INDEX IF NOT EXISTS idx_llm_models_order
    ON llm_models (visible, available, pinned, priority);

CREATE UNIQUE INDEX IF NOT EXISTS idx_llm_models_one_pin
    ON llm_models (pinned) WHERE pinned = 1;
