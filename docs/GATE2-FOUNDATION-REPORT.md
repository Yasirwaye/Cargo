# Gate report: Phase 0 and Phase 1 (Foundation)

Status of each acceptance test, with where the evidence is. "CI" means the tests ran on a real Windows machine (GitHub `windows-latest`) and on Linux; the same tests also pass on the Mac.
Honest summary: **both phases are complete in software, with a short, named carry-over list** (section 4). Physical Windows testing waits for the installer, as agreed.

## 1. Phase 0 acceptance tests (the 13 in the plan)

| Test | Verdict | Evidence |
|---|---|---|
| P0-1 Encryption on Windows | **Passed** (software). Laptop later. | Real DPAPI key protection; same account opens, SYSTEM refused; file and write-ahead log unreadable; speed 18 ms vs 13 ms per 10,000 inserts (`docs/WINDOWS-TEST-RESULTS.md`) |
| P0-2 Driver decision | **Decided:** `sqlcipher3-wheels` 0.5.7 | Works on macOS, Linux, Windows, and inside the packaged `.exe`. All driver code is in `database/driver.py`. |
| P0-3 Backup | **Passed**, except key escrow (carry-over A) | Backups while writing, restore identical, encrypted, verified before use; rolling hourly/daily kept; safety copy before a restore |
| P0-4 Recovery | **Passed** (software). Real power cut on the laptop later. | 20 forced crashes mid-write, nothing confirmed lost; damaged file detected; backup restores; unsent changes can be saved to an encrypted file and loaded on a replacement PC |
| P0-5 Upgrade | **Passed** | 100,000 rows with 500 unsent changes; failure rolls back; verified backup first |
| P0-6 Sync | **Passed** | 87 Phase 1 tests incl. two-PC convergence, duplicates, lost answers, cut pulls, overlapping edits, simulation of 5 PCs on a bad network (3 seeds) |
| P0-7 Offline numbering | **Passed** | Blocks per PC, never overlap even when requested at the same moment, per year, foreign numbers refused, running out offline gives a clear message, a replacement PC may use a switched-off PC's numbers |
| P0-8 Conflicts | **Passed** | Descriptive fields merge; sensitive ones are held for a manager with the old value kept; the overlapping-write race is closed by a guard |
| P0-9 Trial, expiry, suspension | **Passed** (simplified model) | Lock levels A and B, grace days, manual lock, extend, clock-rollback, offline decision, export in every state, unsent changes survive a lock |
| P0-10 Printing on the real printer | **Not yet** (needs the printer). Software path passed. | Barcode and QR decode from the drawn label; A4 prints exactly A4 through the Windows print system; paper-size finding recorded |
| P0-11 Installable phone page | **Not yet** (needs a deployed page and a phone). The viewer page's API passed. | Viewer reads per currency, can never write, is cut off at once |
| P0-12 Self-hosting fallback | **Not needed** | Own sync works; free Cloudflare limits are fine (Phase 0 measurement) |
| P0-13 Installation check | **Passed on CI**, real PC later | The installer builds, installs silently and the installed program starts (`.github/workflows/build.yml`) |

## 2. Phase 1 plan items

| # | Item | Verdict |
|---|---|---|
| 1.1 | CI | **Done**: Windows + Linux tests on every push; installer build |
| 1.2 | Schema v1 | **Done** for the pilot's core tables (one shared file for app and cloud, checked by a test). Manifests, handovers, closings, printing tables come later as upgrade files. |
| 1.3 | Encrypted database layer | **Done**: backups, rolling retention, restore with safety copy, integrity check. Carry-over A and B below. |
| 1.4 | Upgrade framework | **Done** |
| 1.5 | Worker | **Done**: signed requests, enrolment, push, pull, blocks, licence, owner API, viewer, plan-limit gate |
| 1.6 | PC sync engine and background sync | **Done**: outbox, push, pull, reconcile, background thread, header status with the 1 h / 8 h / 24 h warning colours |
| 1.7 | Licence and lock | **Done**: lock levels, grace, clock check, lock screen with Export, banner for read-only; server and PC both enforce |
| 1.8 | PINs and users | **Done**: personal PINs, easy PINs refused, lockout 30 s / 5 min that survives closing the app, temporary PINs by a manager, Reset PIN from the dashboard reaches every PC |
| 1.9 | Owner dashboard | **Done**: companies, branches (plan-limit gate), staff, one-time codes, extend / lock / unlock / level / grace, switch off a PC, Reset PIN, viewers, export, audit |
| 1.10 | Shared rules | **Done** |
| 1.11 | Simulation | **Done**: 5 PCs, 3 seeds, 597 random actions, bad networks |
| App window | PySide6 app: sign-in, enrolment, role-based tabs, Management | **Done** (pages for Phases 2 to 5 are placeholders that say which phase builds them) |
| Installer | Windows installer built by GitHub Actions | **Done**: you will download it from the Actions page |

## 3. The 16 foundation tests of the plan (section 18)

| # | Test | Verdict | Where |
|---|---|---|---|
| T1 | Simultaneous offline creation | Passed | `test_sync_engine.ConvergenceTests`, simulation |
| T2 | Reference allocation incl. year boundary | Passed | `test_sync_engine.NumberAndScopeTests` |
| T3 | Duplicate uploads | Passed | repeated sends, lost answer |
| T4 | Interrupted synchronization | Passed | cut pull, lost answer, simulation with dropped connections |
| T5 | Reconnect after long offline | Passed up to about 300 queued changes per PC; a 1,000-change backlog was not run |
| T6 | Conflict handling | Passed | merge, held weight, flagged status step, duplicate payment, overlapping edit |
| T7 | Permission changes | Partly: switched-off users, switched-off PC, role limits are enforced. The "accept but flag work done before a revocation" policy is **not** built (carry-over D) |
| T8 | Clock skew | Passed for detection and warning (wrong clock refused with a clear message); ordering by adjusted time is not built |
| T9 | Mobile live view | Passed at the API level (viewer reads fresh data; cannot write). On a real phone: later |
| T10 | Backup and recovery | Mostly passed; see carry-overs A and B |
| T11 | Encryption | Passed on Windows |
| T12 | Migration with pending changes | Passed |
| T13 | Suspension while offline | Passed (simplified lock model) |
| T14 | Server restore | **Not built** (carry-over C). The export and restore of the cloud database itself works. |
| T15 | Tenant isolation | Passed | other company and other branch see nothing; cannot touch each other's rows |
| T16 | Soak | Short random soak only (3 simulations); no 4-hour soak |

"Three consecutive runs" for T1, T3, T4: the sync tests have passed in every CI run since they were added, on Windows and Linux.

## 4. Carry-over list (not built; none blocks Phase 2)

| ID | Item | Why it matters | Planned |
|---|---|---|---|
| A | **Escrow of the backup key.** Backups are encrypted with this PC's key, which only that Windows account can unwrap. | If a PC's disk dies, its backup file cannot be opened elsewhere. The server still holds everything that was synced, and "Save unsent changes" covers a PC that is failing but still running. | Phase 7 |
| B | **A Restore screen in Management.** The restore function exists and is tested; there is no button yet. | Recovery from a damaged database needs a screen for staff. | Phase 5 (admin screens) |
| C | **Server-restore recovery** (a restore epoch, PCs re-send what the restored server lost). | If the cloud database were ever rolled back, PCs ahead of it would not notice. | Phase 7 restore drill |
| D | **Late-authorized changes:** work a PC did offline before its user was switched off is currently refused rather than kept and flagged. | A refused change is shown to staff and kept in the outbox, but the local row is removed. | Phase 7 |
| E | **Real Cloudflare re-measurement** of the Phase 1 Worker (it does more per change than the Phase 0 one), including a 50-change batch of about 250 statements. | The free-plan CPU limit and batch limits are unproven for the new Worker. | **Needs your approval to deploy a test again** |
| F | Physical checks: real printer, real power cut, phone scanning, install on a real PC and SmartScreen, phone page on a home screen. | Cannot be automated. | When you test the installer |
