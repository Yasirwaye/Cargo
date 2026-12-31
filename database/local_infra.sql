-- Tables that exist only on the computer: settings, the outbox of unsent changes, the sync position and the reference-number blocks.
CREATE TABLE app_config (key TEXT PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE outbox (                                    -- every change is written here in the SAME transaction as the change itself
    n INTEGER PRIMARY KEY AUTOINCREMENT, mutation_id TEXT NOT NULL UNIQUE, payload TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'pending' CHECK (state IN ('pending', 'done', 'rejected')),
    attempts INTEGER NOT NULL DEFAULT 0, result TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')));
CREATE INDEX idx_outbox_state ON outbox (state, n);

CREATE TABLE reconcile_queue (                           -- rows whose change was refused, held or flagged: the server's version replaces ours
    tbl TEXT NOT NULL, row_id TEXT NOT NULL, PRIMARY KEY (tbl, row_id));

CREATE TABLE sync_state (key TEXT PRIMARY KEY, value TEXT NOT NULL);   -- last_seq, last_sync_at, epoch ...

CREATE TABLE number_blocks (                             -- ranges of reference numbers this computer may use while offline
    id INTEGER PRIMARY KEY AUTOINCREMENT, scope TEXT NOT NULL, year INTEGER NOT NULL, next INTEGER NOT NULL, last INTEGER NOT NULL);
