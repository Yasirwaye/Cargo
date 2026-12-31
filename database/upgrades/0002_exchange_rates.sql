-- The USD to KES rate, set by a manager and shared with every computer. Only ever added to: the newest row is "today's rate".
CREATE TABLE exchange_rates (
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL,
    rate_date TEXT NOT NULL,                              -- the business date (East Africa time) the rate was set for
    usd_in_kes TEXT NOT NULL,                             -- exact decimal text, for example 129.5
    set_by TEXT, created_at TEXT NOT NULL);
CREATE INDEX idx_exchange_rates_date ON exchange_rates (tenant_id, rate_date, created_at);
