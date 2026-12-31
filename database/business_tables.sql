-- Business tables. This ONE file is used by the app's local database AND by the cloud database (tools/build_cloud_schema.py),
-- so the two can never drift apart. Rules for every table here:
--   * ids are UUIDs made on the computer that creates the row (nothing is numbered by a counter)
--   * every row carries tenant_id (the company) and branch_id
--   * money is a whole number of minor units (cents) plus a currency; never a decimal
--   * payments, charges, events and the audit log are only ever added to

CREATE TABLE branches (
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL,   -- branch_id repeats id so every table is scoped the same way
    code TEXT NOT NULL, name TEXT NOT NULL, timezone TEXT NOT NULL DEFAULT 'Africa/Nairobi',
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'restricted', 'suspended', 'inactive')),
    row_rev INTEGER NOT NULL DEFAULT 1, UNIQUE (tenant_id, code));

CREATE TABLE users (
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL,   -- branch_id = the user's home branch
    name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('owner', 'manager', 'counter', 'warehouse', 'accountant')),
    pin_hash TEXT NOT NULL DEFAULT '', must_change_pin INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'disabled')),
    created_at TEXT NOT NULL, row_rev INTEGER NOT NULL DEFAULT 1);

CREATE TABLE customers (
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL,
    name TEXT NOT NULL, phone TEXT, phone_normalized TEXT, email TEXT, residence TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '',
    created_by TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, row_rev INTEGER NOT NULL DEFAULT 1);
CREATE INDEX idx_customers_phone ON customers (tenant_id, phone_normalized);

CREATE TABLE shipments (
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL,
    ref TEXT NOT NULL,                                   -- LBC-NBO-2026-000457, unique per company only
    customer_id TEXT REFERENCES customers (id),
    sender_snapshot TEXT NOT NULL DEFAULT '{}', recipient_snapshot TEXT NOT NULL DEFAULT '{}',   -- frozen copies, so documents never change
    destination_country TEXT NOT NULL DEFAULT '', contents_category TEXT NOT NULL DEFAULT '',
    declared_value_minor INTEGER NOT NULL DEFAULT 0 CHECK (declared_value_minor >= 0),
    currency TEXT NOT NULL DEFAULT 'KES' CHECK (currency IN ('KES', 'USD')),
    carrier TEXT NOT NULL DEFAULT '', carrier_service TEXT NOT NULL DEFAULT '', tracking_no TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '', packaging_notes TEXT NOT NULL DEFAULT '',
    derived_status TEXT NOT NULL DEFAULT 'CREATED',
    created_by TEXT, created_at TEXT NOT NULL, voided_at TEXT, void_reason TEXT NOT NULL DEFAULT '',
    row_rev INTEGER NOT NULL DEFAULT 1, UNIQUE (tenant_id, ref));
CREATE INDEX idx_shipments_status ON shipments (tenant_id, derived_status);
CREATE INDEX idx_shipments_customer ON shipments (customer_id);

CREATE TABLE shipment_packages (
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL,
    shipment_id TEXT NOT NULL REFERENCES shipments (id), package_no INTEGER NOT NULL CHECK (package_no > 0),
    package_ref TEXT NOT NULL,                           -- LBC-NBO-2026-000457-P01
    weight_g INTEGER NOT NULL DEFAULT 0 CHECK (weight_g >= 0),
    length_mm INTEGER NOT NULL DEFAULT 0, width_mm INTEGER NOT NULL DEFAULT 0, height_mm INTEGER NOT NULL DEFAULT 0,
    description TEXT NOT NULL DEFAULT '', packaging_type TEXT NOT NULL DEFAULT '', fragile INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL, voided_at TEXT, row_rev INTEGER NOT NULL DEFAULT 1, UNIQUE (shipment_id, package_no));

CREATE TABLE shipment_charges (                          -- only added to; a correction is a new line (a discount is negative)
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL,
    shipment_id TEXT NOT NULL REFERENCES shipments (id),
    kind TEXT NOT NULL CHECK (kind IN ('freight', 'packaging', 'insurance', 'discount', 'other')),
    description TEXT NOT NULL DEFAULT '', amount_minor INTEGER NOT NULL, currency TEXT NOT NULL CHECK (currency IN ('KES', 'USD')),
    created_by TEXT, approved_by TEXT, created_at TEXT NOT NULL);

CREATE TABLE payments (                                  -- only added to; a mistake is corrected by a reversal
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL,
    shipment_id TEXT NOT NULL REFERENCES shipments (id),
    entry_type TEXT NOT NULL DEFAULT 'payment' CHECK (entry_type IN ('payment', 'reversal')),
    amount_minor INTEGER NOT NULL CHECK (amount_minor > 0), currency TEXT NOT NULL CHECK (currency IN ('KES', 'USD')),
    method TEXT NOT NULL DEFAULT 'cash', reference TEXT NOT NULL DEFAULT '', receipt_no TEXT,
    rate_to_shipment_ccy TEXT,                           -- the exact rate used when the payment currency differs from the shipment's
    amount_in_shipment_ccy_minor INTEGER,
    reverses_payment_id TEXT REFERENCES payments (id), reason TEXT NOT NULL DEFAULT '',
    received_by TEXT, approved_by TEXT, created_at TEXT NOT NULL);
CREATE INDEX idx_payments_shipment ON payments (shipment_id);

CREATE TABLE shipment_events (                           -- only added to; the status of a shipment is worked out from these
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL,
    shipment_id TEXT NOT NULL REFERENCES shipments (id), package_id TEXT,
    type TEXT NOT NULL, validation_state TEXT NOT NULL DEFAULT 'accepted' CHECK (validation_state IN ('accepted', 'flagged')),
    actor_user_id TEXT, device_id TEXT, note TEXT NOT NULL DEFAULT '', occurred_at TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE INDEX idx_events_shipment ON shipment_events (shipment_id);

CREATE TABLE review_items (                              -- things a manager must decide
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL,
    kind TEXT NOT NULL, entity_table TEXT NOT NULL DEFAULT '', entity_id TEXT NOT NULL DEFAULT '', field TEXT NOT NULL DEFAULT '',
    base_value TEXT NOT NULL DEFAULT '', current_value TEXT NOT NULL DEFAULT '', incoming_value TEXT NOT NULL DEFAULT '',
    mutation_id TEXT NOT NULL DEFAULT '', device_id TEXT NOT NULL DEFAULT '', submitted_by TEXT,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'accepted', 'rejected', 'edited')),
    resolution_note TEXT NOT NULL DEFAULT '', resolved_by TEXT, resolved_at TEXT, created_at TEXT NOT NULL, row_rev INTEGER NOT NULL DEFAULT 1);

CREATE TABLE audit_log (                                 -- only added to
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL,
    actor_user_id TEXT, device_id TEXT, action TEXT NOT NULL, entity_table TEXT NOT NULL DEFAULT '', entity_id TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT '{}', at TEXT NOT NULL);
