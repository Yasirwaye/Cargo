-- Invoices: numbered, frozen when issued, and voided (never deleted) with a reason. The number series runs per branch and year and is never reused, even after a void.

CREATE TABLE invoices (
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL,
    shipment_id TEXT NOT NULL REFERENCES shipments (id), invoice_no TEXT NOT NULL,
    currency TEXT NOT NULL CHECK (currency IN ('KES', 'USD')), total_minor INTEGER NOT NULL CHECK (total_minor >= 0),
    lines TEXT NOT NULL DEFAULT '[]',                    -- the charges as they were when the invoice was issued: [[description, amount_minor], ...]
    bill_to TEXT NOT NULL DEFAULT '{}',                  -- who it was made out to, as it was then
    status TEXT NOT NULL DEFAULT 'issued' CHECK (status IN ('issued', 'voided')),
    issued_by TEXT, issued_at TEXT NOT NULL, voided_by TEXT, voided_at TEXT, void_reason TEXT NOT NULL DEFAULT '',
    row_rev INTEGER NOT NULL DEFAULT 1, UNIQUE (tenant_id, invoice_no));
CREATE INDEX idx_invoices_shipment ON invoices (shipment_id);
