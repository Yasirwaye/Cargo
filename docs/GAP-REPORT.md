# What is missing, what is only partly done, and what I changed (whole-system review before Phase 7 exit)

Compared against the specification (v1.2), the desktop plan (v1.4) and the phase plan. "Tested" means an automated test exists and passes; "needs you" means it can only be checked on your hardware or needs your decision.

## Fixed during this review

| Finding | Fix |
|---|---|
| The installer did **not** contain the database upgrades (found in Phase 3) | fixed; the installer self-test now fails if they or the fonts are missing |
| A computer of one branch could read and change another branch's shipments of the SAME company (the server only checked the company) | every server lookup is now limited to the computer's own branch, and a person of one branch cannot act through another branch's computer (tests: `tests/test_security.py`) |
| The Balances list and the outstanding report only looked at the newest 5,000 shipments: an older unpaid shipment would have silently been missing | rewritten to find every unpaid shipment (test with 5,200 shipments) |
| Balances and reports slowed down as shipments piled up (no index on charges) | indexes added (database upgrade 7): 1.5 s became 27 ms with 10,000 shipments |
| Oversized or broken requests could crash the server function instead of being refused | refused cleanly (413 / 400); text longer than 5,000 characters is refused |
| Spec T13 (lock while a computer is offline): a locked computer could never deliver work made before the lock | work made **before** the lock moment is now accepted when it arrives, work made after is refused and kept on the computer; work arriving more than 72 hours late is accepted and marked for the owner |
| Spec T14 (server restore): no way to rebuild the server database | `tools/d1_backup.py` + `tools/d1_restore.py` + a new "epoch" (every computer refetches everything) + an owner-controlled recovery window in which computers re-send what the restored server lacks (never overwriting a row) |
| Spec 9.3 (offline sign-in limit): a computer that never connected could keep signing people in forever | after 7 days without reaching the server, sign-in is refused until it connects (data, export and the licence screen are not affected) |
| Soak harness assumed exactly 5 computers | now any number; a 20-computer run passes |

## Closed since: delivery photos and attachments, invoice numbering, issuing and voiding

| Item | What exists now |
|---|---|
| Invoices | Each invoice has a number from the branch's own series (`INV-NBO-2027-000001`, per computer blocks like shipments, so it works offline and never clashes), shows the charges **as they were when issued**, belongs to one shipment, and only one is in force per shipment. *Invoice...* on the shipment page issues it (asks first) and prints or saves it. A wrong invoice is **voided** with a reason by a manager, owner or accountant: it stays on record, prints with VOIDED and the reason, its number is never reused, and a new one can be issued. Voiding changes no money. The server checks the number is from that computer's block, the total equals the charges, the currency matches, and nobody can void without a reason. New report "Invoices (issued and voided)" with CSV; the daily summary lists them; the phone shows them; the full export includes them. |
| Photos and files | On any shipment: *Attach a file...* (photo, screenshot or PDF). A photo is shrunk on the computer to at most 350 KB (JPEG), a PDF must be under 350 KB, at most 10 per shipment, and a company is capped at 200 MB (the free database is 500 MB). *Confirm delivery* has *Attach a photo or screenshot of the delivery* (checked before anything is recorded). The other computers fetch the files in the background so they are there offline; the phone shows a photo when you tap *Show photo*. The custody timeline lists "Delivery photo attached". The full export writes the files into `attachments/<shipment reference>/`. The server checks the file really is a JPEG, PNG or PDF, its size and its SHA-256. |

## Still missing or partial (nothing here loses data)

| # | Item | Spec | Status | My suggestion |
|---|---|---|---|---|
| 1 | **Discount approval thresholds**: a counter clerk can add any discount | 9.5 | not built | build before go-live if the company wants control (a percentage a counter may give; above it a manager adds it). About half a day. |
| 2 | ~~Delivery photo / attachments~~ | 4.5 | **built** (see below) | |
| 3 | **Customer merge** and duplicate-customer review items | 9.5 | warning when typing a phone number that exists; no merge | add if duplicates become a nuisance |
| 4 | ~~Invoice numbering, issuing and voiding~~ | 9.5 | **built** (see below) | |
| 5 | **Carrier cost and margin** (never visible to counter staff) | 9.5 | not built | not needed for the pilot |
| 6 | **Disabled user while offline: "late authorised" flag** | 9.4 | a switched-off person's changes are simply refused by the server | acceptable for one branch; refine later |
| 7 | **Suspension "held transactions" screen** (class B work held for the owner to apply or discard) | 13.3 | class A is kept, class B is refused and stays on the computer | acceptable: after a lock the program is read-only anyway |
| 8 | **Claims module** | 20.11 | deferred by plan | notes are used |
| 9 | **Second branch, transfers between branches** | Stage 3 | by design not built | only after the trial is approved |
| 10 | **Code-signing certificate** | lean plan | deferred by plan: Windows shows a "Run anyway" warning on install | buy when the subscription is signed |
| 11 | Admin-token brute force: the dashboard has no lockout (the token is long and random, so guessing is not realistic) | 12 | not built | fine; a Cloudflare rate-limit rule can be added in production |
| 12 | Report PDFs | 5.1 | CSV only (as planned) | |
| 13 | "Support" role, TOTP 2FA | 9.1 | replaced by the simpler PIN model you approved | |
| 14 | Request counting against the shared 100,000/day Cloudflare limit | 7.3 | watch it in the Cloudflare dashboard (runbook explains) | |

## Needs you (physical or a decision)

| Item | Why it cannot be done here |
|---|---|
| Run the Windows installer on a real Windows laptop (and a clean Windows user) | no Windows machine here; CI does install, upgrade-over-an-old-install and run on a real Windows runner every time |
| Printers: label printer model and roll size, print, scan with three phone scanner apps | no printer connected |
| Phone viewer on your phone | I could not open it in a real browser; its script is tested against a fake browser |
| 48-hour soak | I ran the same harness for minutes (20 computers); start `python tools/soak.py 2880 20` on a spare computer for the full 48 hours |
| Production Cloudflare account, own domain, nightly off-site backup schedule | needs your account and domain (steps in `docs/PRODUCTION-SETUP.md`) |
| Pilot agreement, trial length, success criteria, Nairobi staff list, A4 wording | business decisions (checklist in `docs/PILOT-AGREEMENT-CHECKLIST.md`) |
| Training sessions and the company's UAT sign-off | people |
