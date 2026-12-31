-- Editable lists, the cash-exchange record, carrier manifests with handover, and the lock after handover.

CREATE TABLE reference_items (                           -- the lists staff choose from: carriers, content categories, payment methods, packaging types
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL,
    list_name TEXT NOT NULL CHECK (list_name IN ('carrier', 'category', 'payment_method', 'packaging_type')),
    code TEXT NOT NULL, name TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',   -- note: a warning for a category, a service for a carrier
    active INTEGER NOT NULL DEFAULT 1,                   -- an item is hidden, never deleted: old shipments still show it
    updated_by TEXT, updated_at TEXT NOT NULL, row_rev INTEGER NOT NULL DEFAULT 1, UNIQUE (tenant_id, list_name, code));

CREATE TABLE cash_exchanges (                            -- cash that moved outside a payment: change handed back, or a swap between currencies. Only added to.
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('change_given', 'currency_swap')),
    payment_id TEXT, shipment_id TEXT,                   -- change_given: the payment that was too large
    from_currency TEXT NOT NULL CHECK (from_currency IN ('KES', 'USD')), from_amount_minor INTEGER NOT NULL CHECK (from_amount_minor > 0),   -- swap: cash RECEIVED
    to_currency TEXT NOT NULL CHECK (to_currency IN ('KES', 'USD')), to_amount_minor INTEGER NOT NULL CHECK (to_amount_minor > 0),            -- cash PAID OUT (the change, or the other half of a swap)
    rate TEXT, applied_in_shipment_ccy_minor INTEGER,    -- change_given: how much of the payment was handed back, in the shipment's currency
    note TEXT NOT NULL DEFAULT '', performed_by TEXT, created_at TEXT NOT NULL);
CREATE INDEX idx_cash_exchanges_payment ON cash_exchanges (payment_id);

CREATE TABLE manifests (                                 -- a list of packed parcels handed to ONE carrier in one go
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL,
    manifest_no TEXT NOT NULL, carrier TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'sealed', 'dispatched', 'cancelled')),
    created_by TEXT, created_at TEXT NOT NULL, sealed_by TEXT, sealed_at TEXT, dispatched_by TEXT, dispatched_at TEXT,
    handed_to_name TEXT NOT NULL DEFAULT '', handed_to_ref TEXT NOT NULL DEFAULT '', packages_counted INTEGER,
    row_rev INTEGER NOT NULL DEFAULT 1, UNIQUE (tenant_id, manifest_no));

CREATE TABLE manifest_items (                            -- one row per package on a manifest; taking one off only sets removed_at
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL,
    manifest_id TEXT NOT NULL REFERENCES manifests (id), shipment_id TEXT NOT NULL REFERENCES shipments (id), package_id TEXT NOT NULL REFERENCES shipment_packages (id),
    added_by TEXT, added_at TEXT NOT NULL, removed_at TEXT, row_rev INTEGER NOT NULL DEFAULT 1, UNIQUE (manifest_id, package_id));
CREATE INDEX idx_manifest_items_shipment ON manifest_items (shipment_id);

CREATE TABLE handovers (                                 -- who gave the parcels to whom, how many, when. Only added to.
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL,
    manifest_id TEXT NOT NULL REFERENCES manifests (id), kind TEXT NOT NULL DEFAULT 'to_carrier' CHECK (kind IN ('to_carrier')),
    from_user_id TEXT, to_name TEXT NOT NULL, to_ref TEXT NOT NULL DEFAULT '', package_count INTEGER NOT NULL, handed_at TEXT NOT NULL, created_at TEXT NOT NULL);

ALTER TABLE shipments ADD COLUMN locked_at TEXT;         -- set at handover: carrier, tracking, weight, size and destination can then only be changed after a manager unlocks
