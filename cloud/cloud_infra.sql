-- Tables that exist only in the cloud database.
CREATE TABLE tenants (                                   -- one row per shipping company
    id TEXT PRIMARY KEY, name TEXT NOT NULL, reference_prefix TEXT NOT NULL DEFAULT 'LBC',
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'suspended', 'cancelled')),
    max_active_branches INTEGER NOT NULL DEFAULT 1, max_devices_per_branch INTEGER NOT NULL DEFAULT 4,
    created_at TEXT NOT NULL);

CREATE TABLE devices (                                   -- a registered PC; it proves who it is with its own signing key
    device_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL, label TEXT NOT NULL DEFAULT '',
    public_key TEXT NOT NULL,                            -- Ed25519, hex. The private half never leaves the PC.
    status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'REVOKED')),
    app_version TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, last_sync_at TEXT);

CREATE TABLE licenses (                                  -- one row per PC, controlled from the owner's dashboard
    device_id TEXT PRIMARY KEY, status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'LOCKED')),
    expires_at TEXT NOT NULL, grace_days INTEGER NOT NULL DEFAULT 0, lock_level TEXT NOT NULL DEFAULT 'B' CHECK (lock_level IN ('A', 'B')));

CREATE TABLE enrolment_codes (                           -- one-time codes the owner hands to a branch to register a new PC
    code_hash TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL, label TEXT NOT NULL DEFAULT '',
    licence_expires_at TEXT NOT NULL, expires_at TEXT NOT NULL, used_at TEXT, used_by_device TEXT);

CREATE TABLE mutations (                                 -- every change ever received, so a repeated send is recognised
    mutation_id TEXT PRIMARY KEY, device_id TEXT NOT NULL, result TEXT NOT NULL, received_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')));

CREATE TABLE change_log (                                -- what other computers pull
    seq INTEGER PRIMARY KEY AUTOINCREMENT, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL,
    tbl TEXT NOT NULL, row_id TEXT NOT NULL, op TEXT NOT NULL, data TEXT NOT NULL);
CREATE INDEX idx_change_log_scope ON change_log (tenant_id, branch_id, seq);

CREATE TABLE number_blocks (
    id INTEGER PRIMARY KEY AUTOINCREMENT, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL, device_id TEXT NOT NULL,
    scope TEXT NOT NULL, year INTEGER NOT NULL, block_start INTEGER NOT NULL, block_end INTEGER NOT NULL,
    UNIQUE (tenant_id, branch_id, scope, year, block_start));

CREATE TABLE viewers (                                   -- phone viewer accounts: read-only by construction
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, branch_id TEXT NOT NULL, name TEXT NOT NULL,
    pin_hash TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'DISABLED')),
    failed_attempts INTEGER NOT NULL DEFAULT 0, locked_until TEXT);

CREATE TABLE _guard (ok INTEGER NOT NULL CHECK (ok = 1)); -- a conditional write that changed nothing inserts NULL here, which cancels the whole batch
