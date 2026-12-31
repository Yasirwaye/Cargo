-- Phase 0 prototype of the cloud database (Cloudflare D1). Every business table has tenant_id and branch_id.
CREATE TABLE IF NOT EXISTS devices (
    machine_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ACTIVE', last_sync_at TEXT);
CREATE TABLE IF NOT EXISTS mutations (          -- idempotency: a mutation id is processed once
    mutation_id TEXT PRIMARY KEY, machine_id TEXT NOT NULL, result TEXT NOT NULL, received_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS change_log (         -- what other computers pull
    seq INTEGER PRIMARY KEY AUTOINCREMENT, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL,
    tbl TEXT NOT NULL, row_id TEXT NOT NULL, op TEXT NOT NULL, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS number_blocks (
    id INTEGER PRIMARY KEY AUTOINCREMENT, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL, machine_id TEXT NOT NULL,
    scope TEXT NOT NULL, year INTEGER NOT NULL, block_start INTEGER NOT NULL, block_end INTEGER NOT NULL,
    UNIQUE (tenant_id, branch_id, scope, year, block_start));
CREATE TABLE IF NOT EXISTS customers (
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL,
    name TEXT NOT NULL, phone TEXT, residence TEXT NOT NULL DEFAULT '', row_rev INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS shipments (
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL, ref TEXT NOT NULL,
    customer_id TEXT, weight_g INTEGER NOT NULL DEFAULT 0, notes TEXT NOT NULL DEFAULT '', packaging_notes TEXT NOT NULL DEFAULT '',
    carrier TEXT NOT NULL DEFAULT '', tracking_no TEXT NOT NULL DEFAULT '', price_minor INTEGER NOT NULL DEFAULT 0,
    currency TEXT NOT NULL DEFAULT 'KES', derived_status TEXT NOT NULL DEFAULT 'CREATED', row_rev INTEGER NOT NULL DEFAULT 1,
    UNIQUE (tenant_id, ref));   -- unique per company, never across companies
CREATE TABLE IF NOT EXISTS payments (           -- append only
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL, shipment_id TEXT NOT NULL,
    entry_type TEXT NOT NULL DEFAULT 'payment', amount_minor INTEGER NOT NULL, currency TEXT NOT NULL, method TEXT NOT NULL,
    reverses_payment_id TEXT, created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS shipment_events (    -- append only
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL, shipment_id TEXT NOT NULL,
    type TEXT NOT NULL, validation_state TEXT NOT NULL DEFAULT 'accepted', actor TEXT, created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS review_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL, kind TEXT NOT NULL,
    entity_table TEXT, entity_id TEXT, field TEXT, base_value TEXT, current_value TEXT, incoming_value TEXT,
    machine_id TEXT, status TEXT NOT NULL DEFAULT 'open', created_at TEXT NOT NULL DEFAULT (datetime('now')));

CREATE TABLE IF NOT EXISTS licenses (            -- one row per computer, controlled from the owner's dashboard
    machine_id TEXT PRIMARY KEY, status TEXT NOT NULL DEFAULT 'ACTIVE',   -- ACTIVE or LOCKED (manual lock)
    expires_at TEXT NOT NULL, grace_days INTEGER NOT NULL DEFAULT 0, lock_level TEXT NOT NULL DEFAULT 'B',
    pin_reset_at REAL);
CREATE TABLE IF NOT EXISTS viewers (             -- phone viewer accounts: read-only by construction
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL, name TEXT NOT NULL,
    pin_hash TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'ACTIVE');
