# Phase 0 progress report (interim, updated 2026-12-31 after the Cloudflare test)

Throwaway prototype code in `phase0/` and `cloud/`. Run on the Mac (Apple Silicon, macOS, Python 3.11, wrangler 4.177 local mode).
**53 automated tests, all passing on the Mac.** A real Cloudflare test deploy was done and measured, then **deleted** (nothing of the prototype remains on your Cloudflare account; Laundry POS was not touched). Nothing has run on Windows yet, no real printer has been used, nothing is committed to git.

## Status per Phase 0 test

| Test | What | Status |
|---|---|---|
| P0-1 | Encrypted database | **Proven on Mac** (SQLCipher via `sqlcipher3-wheels`): file and write-ahead log unreadable, standard SQLite refuses it, wrong key fails, backup stays encrypted. **Not proven on Windows**: the Windows key protection (DPAPI) is written but never run. |
| P0-2 | Backup, damage, crashes | **Proven on Mac**: 5 backups while writing, restore identical, 4 of 4 damage cases detected, **20 forced crashes, 148,994+ acknowledged shipments, none lost, no change ever separated from its outbox row**. A forced process kill is not a power cut: the real power-off test is for the laptop. |
| P0-3 | Upgrade with unsent changes | **Proven on Mac**: 100,000 rows upgraded in 0.2-0.3 s with a verified backup first; forced failure rolls back completely (still version 1, 500 unsent changes intact); backup restores the old version. |
| P0-4 | Sync of two computers | **Proven locally** (Worker on a local D1 copy): 240 changes created offline on two computers converge to identical data; same push sent 5 times stores once; reply lost after the server saved, resend causes no duplicate; pull cut in the middle applies nothing half and resumes; simultaneous pushes from two threads fine. |
| P0-5 | Offline reference numbers | **Proven locally**: unique across computers, a computer cannot use numbers outside its own block, 16 simultaneous block requests none overlapped or failed, exhaustion gives a clear message. |
| P0-6 | Rules and scoping | **Proven locally**: descriptive fields merge, conflicting weight held for review with the old value kept, payments cannot be edited, duplicate payment flagged, reversal accepted, invalid status step kept as a fact and flagged, another branch's device receives none of Nairobi's data, unregistered or revoked computers refused, two companies can both issue number 000001. |
| P0-7 | Label printing | **Proven on Mac to the pixel**: Code 128 and QR decode correctly from the rendered 203 dpi label (and 300 dpi) using an independent reader; barcode 77 mm wide fits the 92 mm area; QR holds no personal data; 3-page PDF at 100 x 150 mm; A4 draft drawn. **Not yet on a real printer or scanned by phone apps.** |
| P0-8 | Lock, expiry, PIN | **Proven**: every state follows the date; manual lock; level A and B; forged, tampered and other-computer licences refused; winding the clock back does not unlock; export works in every state including no server; PIN rules, 30 s and 5 min lockouts, recovery code; developer Reset PIN works once, only for its computer, only if signed, expires after 30 minutes; staff temporary PIN must be changed. |
| P0-9 | Expiry while offline, phone viewer | **Proven locally**: work made before the lock is kept and accepted once the owner extends; a locked computer can read but not write; phone viewer: wrong PIN refused, every write route refused (405 or 401), disabled viewer cut off at the next request, a viewer sees only its own branch. |
| P0-10 | Cloud database backup and restore | **Proven locally**: `wrangler d1 export` then restore into a fresh database; every table identical; PCs carry on; a new PC receives all data. The real remote export is the same command with `--remote` and still has to be tried on your real database. |
| P0-11 | Installable phone page | Not started (needs a phone). |
| P0-12 | Self-hosting fallback | Not needed unless Cloudflare limits fail; not started. |
| P0-13 | Installation reality check | Not started (needs the laptop). |

## Findings that change the plan (read these)

1. **A bug the tests caught: references were unique across all companies.** One company's `LBC-NBO-2026-000001` blocked another's. Fixed (unique per company, with a regression test). Lesson: every unique rule in the real schema must include the company.
2. **The prototype trusts a computer's ID as if it were a password. It is not secret.** Anyone who learns or guesses an ID could send data as that computer. The Foundation phase must give each PC its own secret (a key pair created at enrolment, requests signed). This is a security requirement, not an option. Laundry POS did not need it because it only receives licences; cargo receives business data.
3. **Race risk in conflict detection.** The Worker reads a shipment, decides, then writes in a second step. Two sensitive edits arriving at the same instant could both pass the check. The simultaneous tests passed (payments are append-only), but the Foundation must make the write conditional (`UPDATE ... WHERE row_rev = ?`) and test it with two truly simultaneous edits.
4. **Real Cloudflare measurements (done, see the section below).** The first version of the Worker was far too slow on the real edge and had to be redesigned; the redesigned one fits the free plan comfortably.
5. **Restore after a server rollback is not built.** If the cloud database were restored to an earlier moment, a PC might be "ahead" of it. The design (a restore epoch and re-sending of kept changes) is in the plan but not in the prototype.
6. **PDF page size comes out 99.8 x 149.9 mm** from Qt's PDF writer (rounding). A real thermal printer uses its driver's size; check on the real printer.
7. **The "empty file" damage case** is treated as damage by an app rule, because a database engine opens an empty file as a new empty database. The real app must treat "no tables" as damaged.
8. **Python 3.11 is needed on the laptop** (the prototype runs on Python 3.11, which is also what the GitHub build uses).

## Real Cloudflare test (2026-12-31, deployed, measured, then deleted)

The Worker ran on a real Worker with a real D1 database (Western Europe), called from this Mac in Kenya. Cloudflare served the requests from its **Nairobi** edge. CPU and wall time are as reported by Cloudflare's own live log.

| What | First design | Redesigned (read once, decide in memory, write once) |
|---|---|---|
| Push of 10 changes | **5,440 ms wall**, 18 ms CPU | about 590 ms wall, 4 ms CPU |
| Push of 50 changes | **over 20 s, timed out** | 590 to 875 ms wall, **3 to 5 ms CPU** |
| Pull, licence, phone viewer read | about 300 ms | 280 to 330 ms (one database call) |
| Number block request | 580 to 600 ms | same |

- Each database call costs **about 300 ms** from the Nairobi edge to the database in Western Europe. The first design asked the database several questions per change, one after another; 50 changes would also have broken the free limit of 50 outgoing calls per request. The redesign makes **two** database round trips per push (one batch of reads, one batch of writes) regardless of size. All 53 local tests still pass with it.
- **Free plan fits:** the worst CPU time of any captured request was 5 ms against the 10 ms limit; no request was cut off. The free plan is workable for the pilot.
- **Cloudflare error 1010:** the real edge refused Python's default client name (HTTP 403 before the Worker even ran). The app must send its own User-Agent, exactly as Laundry POS does. Fixed in the prototype client.
- **Everything passed on the real edge:** two computers converged to identical data; resending 50 changes was recognised as all duplicates; the test-only header and admin routes do not exist in production; the licence signed on the edge verified in the app with only the public key; an expired computer was locked and its push refused (403); the phone viewer could read, every write attempt was refused, and a wrong PIN was refused.
- **Real backup route:** `wrangler d1 export --remote` produced a 236 KB file that restored into a fresh database with every table count identical.
- **Limits of this measurement:** Cloudflare's live log captured only 13 of the 25 requests sent (all five main pushes were captured), so some requests were not measured. The test used one computer pair, not a branch's real daily load. Wall times depend on the distance to the database; Cloudflare offers a database location hint (nearest options are Europe), not tried.
- **Not yet tested:** a failed batch falling back to one-change-at-a-time (written, exercised only by the local suite's lost-answer case), and a "poison" change that fails every time would be retried forever (the Foundation must turn a second failure into a clear rejection).

## Still to do for Phase 0

- Windows laptop: the steps in `docs/WINDOWS-LAPTOP-GUIDE.md` (setup, encryption and crash tests, the DPAPI user check, printing on the real printer, phone scan test).
- Phone: install-to-home-screen test of the viewer page (needs the page deployed or tunnelled).
- Final Phase 0 report and recommendation to you.
