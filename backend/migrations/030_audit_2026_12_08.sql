-- 030: fixes from the 2026-12-08 audit.
--
-- DOM-01: keep the frozen commission rate on `sales`. `commission` remains the
--         total earned; recalculating a quantity update must never treat that
--         total as a per-unit rate.
-- AG2-04: a projection records the last event it folded so the runtime can
--         detect a stale or truncated `conversation_state`.
-- AG2-02: real Telegram punishments are counted separately from normal send
--         attempts, so local pacing never burns delivery retries.

ALTER TABLE sales ADD COLUMN commission_rate REAL;

UPDATE sales
   SET commission_rate = COALESCE(
       (SELECT cl.commission_rate
          FROM commission_ledger cl
         WHERE cl.sale_id = sales.id),
       CASE WHEN quantity > 0 THEN commission / quantity ELSE commission END
   )
 WHERE commission_rate IS NULL;

ALTER TABLE conversation_state
    ADD COLUMN last_event_id INTEGER NOT NULL DEFAULT 0;

ALTER TABLE outbox
    ADD COLUMN rate_limit_hits INTEGER NOT NULL DEFAULT 0;
