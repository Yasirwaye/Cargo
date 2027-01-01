-- Attachments: a photo or screenshot of a delivery, a scanned document, a PDF. The details (which shipment, what it is, who added it) are shared like any record;
-- the file's bytes are kept in attachment_files and travel by their own calls (they are small: a photo is shrunk to at most 350 KB before it is saved).

CREATE TABLE attachments (                               -- only added to
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL,
    shipment_id TEXT NOT NULL REFERENCES shipments (id),
    kind TEXT NOT NULL CHECK (kind IN ('delivery_photo', 'document', 'other')),
    filename TEXT NOT NULL, mime TEXT NOT NULL CHECK (mime IN ('image/jpeg', 'image/png', 'application/pdf')),
    size_bytes INTEGER NOT NULL CHECK (size_bytes > 0 AND size_bytes <= 400000), sha256 TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '', created_by TEXT, created_at TEXT NOT NULL, row_rev INTEGER NOT NULL DEFAULT 1);
CREATE INDEX idx_attachments_shipment ON attachments (shipment_id);

CREATE TABLE attachment_files (                          -- the bytes; id is the attachment's id. Not part of the normal change feed.
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL,
    data BLOB NOT NULL, mime TEXT NOT NULL, sha256 TEXT NOT NULL, uploaded INTEGER NOT NULL DEFAULT 0);   -- uploaded: 1 once the server has it (used on the computers)
