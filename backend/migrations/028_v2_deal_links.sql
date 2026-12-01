-- 028: link the deterministic sales/escalations domain to v2 deals.
--
-- Deals remain the commercial focus; sales remain the financial authority.
-- Both links are nullable so v1 rows continue to work unchanged.

ALTER TABLE sales ADD COLUMN deal_id INTEGER REFERENCES deals(id) ON DELETE SET NULL;
ALTER TABLE escalations ADD COLUMN deal_id INTEGER REFERENCES deals(id) ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS idx_sales_deal
    ON sales (deal_id);
CREATE INDEX IF NOT EXISTS idx_escalations_deal
    ON escalations (deal_id);
