# Windows test results (automatic, on a real Windows machine)

Every push runs the whole test suite on GitHub's `windows-latest` machine (a real Windows Server, not a simulation) and on Linux.
Run used for this report: https://github.com/Yasirwaye/Cargo/actions/runs/53034836245 (all green).

## Proven on real Windows

| What | Result |
|---|---|
| Phase 0 tests (53) | All pass |
| Phase 1 tests (56: database, identity, sync, schema) | All pass, including the sync tests against the real Worker engine (`workerd`) running on Windows |
| **Database key protected by the real Windows data-protection API (DPAPI)** | Key protection backend reported `windows-dpapi`; protect and unprotect round trip works |
| **The key is tied to one Windows account** | The same account opened the database; a different account (SYSTEM) was **refused** (Windows error 3, it has no access to that account's key material) |
| **Encrypted database on Windows** | File and write-ahead log unreadable without the key; 10,000 inserts 18 ms encrypted vs 13 ms plain; 1,000 lookups 4 ms vs 11 ms |
| **Forced crashes in the middle of writing** | 20 process kills (TerminateProcess), about 13,000 acknowledged shipments, none lost, no change ever separated from its outbox row |
| Backups while writing, restore, damage detection, upgrade of 100,000 rows with unsent changes | All pass (upgrade 0.6 s) |
| **Packaged into one `.exe` with PyInstaller and run** | Works: encrypted database, DPAPI key protection, signing, bundled SQL files and shared rules, verified backup |
| Label barcode and QR decoded from the drawn label by an independent reader | 4 of 4 references, at 203 and 300 dpi |
| Signed requests, enrolment, locked PC keeps its changes, Reset PIN, phone viewer read-only | All pass |
| Printing through Qt and the Windows print system | Works for A4 (2 pages, exact A4). See the finding below for labels |

## Findings from this testing

1. **A harness bug, not a product bug:** the first hang on Windows was caused by stopping `wrangler` only half (its Node parent kept running and held the port). Fixed by stopping the whole process tree. The product code was not involved.
2. **Paper sizes depend on the printer driver.** Printing the 100 x 150 mm label through "Microsoft Print to PDF" produced **Letter-size** pages: that driver ignored the custom size. A real label printer's driver normally offers its own label sizes, but the app must let the user **choose from the sizes the driver lists** and check what actually came out. This is now a requirement for Phase 3 (printer setup screen).
3. The test machine is Windows **Server**, not Windows 10 or 11 desktop. The key protection, database and packaging behave the same, but the desktop editions are still checked when you test the `.exe` on your laptop.

## Still needs your laptop or your hands (cannot be done automatically)

- The **real label printer**: its driver's paper sizes, print quality, barcode scanning with three phone apps.
- A **real power cut** (pulling the plug), as opposed to killing the program.
- The **installer** on a clean Windows 10/11 PC (SmartScreen message, antivirus), once the installer exists.
- The **phone viewer page** installed to a phone's home screen (the page is not deployed yet).
