-- Print history: every print and PDF is written down with the exact content that was printed, so a reprint can be drawn from the same snapshot.

CREATE TABLE print_jobs (                                -- only added to, never changed
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL,
    doc_type TEXT NOT NULL CHECK (doc_type IN ('label', 'master_label', 'consignment_note', 'receipt', 'invoice', 'manifest')),
    entity_id TEXT NOT NULL, entity_ref TEXT NOT NULL DEFAULT '',     -- the shipment, payment or manifest, and the reference people know it by
    kind TEXT NOT NULL CHECK (kind IN ('original', 'reprint')), reason TEXT NOT NULL DEFAULT '',   -- a reprint always has a reason
    copies INTEGER NOT NULL DEFAULT 1, destination TEXT NOT NULL CHECK (destination IN ('printer', 'pdf')), printer_name TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK (status IN ('sent', 'failed')), error TEXT NOT NULL DEFAULT '',
    snapshot TEXT NOT NULL, printed_by TEXT, created_at TEXT NOT NULL);
CREATE INDEX idx_print_jobs_entity ON print_jobs (doc_type, entity_id);
