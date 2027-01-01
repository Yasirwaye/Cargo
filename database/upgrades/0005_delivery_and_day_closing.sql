-- Delivery confirmation (who received it, when) and the end-of-day cash count, one per currency.

CREATE TABLE delivery_confirmations (                    -- only added to
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL,
    shipment_id TEXT NOT NULL REFERENCES shipments (id), receiver_name TEXT NOT NULL, delivered_on TEXT NOT NULL,   -- delivered_on: the date the receiver got it (YYYY-MM-DD)
    note TEXT NOT NULL DEFAULT '', recorded_by TEXT, created_at TEXT NOT NULL);
CREATE INDEX idx_delivery_shipment ON delivery_confirmations (shipment_id);

CREATE TABLE day_closings (                              -- one row per day and currency; KES and USD are counted and approved separately
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL,
    business_date TEXT NOT NULL, currency TEXT NOT NULL CHECK (currency IN ('KES', 'USD')),
    expected_minor INTEGER NOT NULL, counted_minor INTEGER NOT NULL CHECK (counted_minor >= 0), variance_minor INTEGER NOT NULL,   -- variance = counted - expected
    detail TEXT NOT NULL DEFAULT '{}',                   -- how the expected figure was made (cash received, reversals, change, swaps in and out)
    note TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
    closed_by TEXT, closed_at TEXT NOT NULL, decided_by TEXT, decided_at TEXT, decision_note TEXT NOT NULL DEFAULT '', row_rev INTEGER NOT NULL DEFAULT 1);
CREATE INDEX idx_day_closings_date ON day_closings (business_date, currency);
