# Phase 1 (Foundation) progress report, first slice

Started in parallel with the Windows laptop tests of Phase 0 (you asked for this; Gate 1 is not formally closed yet).
The encrypted-database library sits behind one file (`database/driver.py`), so if the laptop tests reject it, only that file changes.

**Tests: 56 new (all passing on the Mac) plus the 53 Phase 0 tests (still passing).** Nothing deployed, nothing committed since the Phase 0 commit.

## Done in this slice

| Plan item | What exists | Status |
|---|---|---|
| 1.2 Schema v1 | `database/business_tables.sql`: companies' branches, users, customers, shipments, packages, charges, payments, events, review items, audit log. UUID ids, whole-number money, KES/USD only, everything scoped by company and branch. **One file feeds both the app and the cloud** (`tools/build_cloud_schema.py`), and a test fails if they ever differ. | Done for the pilot's core tables. Manifests, handovers, closings, printing tables arrive later as upgrade files. |
| 1.3 Encrypted database layer | `database/connection.py`: an instance per PC, transactions, verified encrypted backups, rolling backups with pruning, restore with a safety copy, integrity check that also rejects empty files. | Done. The *schedule* (hourly/daily timers) belongs to the app shell. |
| 1.4 Upgrade framework | `database/init_db.py`: verified backup first, one all-or-nothing transaction, refuses a database from a newer version, new databases are built directly at the latest version. | Done and tested with 500 unsent changes. |
| 1.5 Worker | `cloud/src/`: signed-request authentication, enrolment, push, pull, number blocks, licence signing, in separate modules. | Core done. Phone viewer routes and the owner dashboard API are not ported yet. |
| 1.6 PC sync engine | `sync/engine.py`, `outbox.py`, `numbers.py`, `identity.py`, `http.py`: outbox, push, pull, offline reference numbers, per-PC identity. | Engine done. The background thread and the header sync label come with the app shell. |
| 1.10 Shared rules | `cloud/rules.json` is read by the Python app and the JavaScript Worker (status steps, field classes, role permissions, currencies, limits). Tests check the rules against the real schema. | Done. |

## The Phase 0 findings, closed

| Finding | Fix | Proof |
|---|---|---|
| A computer's id was treated like a password | Every PC has its own Ed25519 key made on the PC; the server holds only the public half; every request is signed over method, path, time, body and id. Enrolment uses a one-time code. | 11 tests: unsigned, altered body, altered path, another PC's key, replayed old request, wrong clock, switched-off PC, reused code, wrong code, bad key, device limit. |
| Conflict check could race | Every update is conditional on the row's revision; a guard cancels the whole batch if it changed; the push is redone change by change from fresh data. | A test makes two pushes truly overlap: the second carrier edit survives, the first is held for review, and the first push's other change is still saved. |
| A change that always fails would retry forever | After the third try it is rejected with a clear message, and it never blocks the good changes in the same push. | Test with a poison change between two good ones. |
| Python's name blocked by Cloudflare (error 1010) | The app sends its own name. | Built into `sync/http.py`. |
| Too slow on the real edge | Reads in one batch, decisions in memory, writes in one batch. | Kept from Phase 0; **must be re-measured on Cloudflare** because the new Worker does more per change (see below). |

## What the 56 tests cover

- **Database (15):** schema, encryption, transactions, backups, restore, damage detection, upgrades (success, failure, newer version).
- **Identity and signed requests (11).**
- **Sync (24):** two PCs creating 160 changes each offline then converging identically; repeated sends; answer lost after save; pull cut in the middle; a PC returning after a long absence (more than one pull page); descriptive merge and held weight clash; the overlapping-edit race; invalid status step; the server's CREATED event; payments (duplicate flag, reversal rules, exchange-rate rule); charges; whole-number money; roles (counter, warehouse, accountant, manager, owner, switched-off and unknown users); number blocks (foreign and unowned numbers, simultaneous requests, running out offline); two companies using number 000001; branch and company isolation; poison change; locked PC keeps its changes and sends them after the unlock; licence signature.
- **Schema parity (6).**

## Not done yet in Phase 1 (next slices)

1. **App shell and background sync:** the PySide6 window, header sync label, hourly/daily backup timers, first-run enrolment screen.
2. **Licence and lock on the PC:** integrate the tested lock-state logic from Phase 0 (levels A and B, grace, clock check, export in every state) with the new licence endpoint, plus the locked screen.
3. **Users and PINs on the PC:** integrate the tested PIN module (owner PIN, recovery code, lockouts, staff temporary PIN) with the synced users table; the developer's Reset PIN message.
4. **Owner dashboard API and page:** pending PCs, enrolment codes, extend, lock, unlock, lock level, grace days, reset PIN, audit.
5. **Phone viewer routes** (read-only) in the new Worker.
6. **Simulation harness** with many fake PCs and random failures, and the full **Gate 2** foundation test report.
7. **Real Cloudflare re-measurement** of the new Worker (needs your approval to deploy a test again).

## Risks to check before they bite

- **Batch size on real D1.** The new Worker adds an audit row per change, so a 50-change push can be about 250 statements in one batch. The prototype's 150 worked on the real database; 250 is untested there. If D1 refuses, the batch is split.
- **CPU on the free plan.** 5 ms was measured for the Phase 0 Worker. The Phase 1 Worker does more work per change (role checks, audit rows, review rows), so it must be measured again.
- **Windows is still unproven.** The GitHub workflow in `.github/workflows/tests.yml` runs the local tests on a real Windows machine (including the real Windows key protection) the first time it is pushed. It has never been run.
- **PIN hashes are on every PC** (needed to sign in offline). They are PBKDF2 with 200,000 rounds and are inside the encrypted database, but a manager's PC holds the verifiers of all users.
