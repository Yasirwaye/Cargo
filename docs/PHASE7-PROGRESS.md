# Phase 7: hardening, deployment and go-live preparation - progress

| Item | What exists | Status |
|---|---|---|
| 7.1 Security checklist | `docs/SECURITY-CHECKLIST.md` maps every risk to a control and a test. New tests found and fixed real holes: a computer of one branch could read and change another branch's shipments (company was checked, branch was not); oversized and broken requests crashed the server function; no limit on text length | done, 11 new tests |
| 7.2 Performance and soak | `tools/perf.py`: with **10,000 shipments** every measured action takes under 70 ms (backup of the whole database 0.2 s); found and fixed a missing index (balances took 1.5 s, now 27 ms) and a bug that hid unpaid shipments older than the newest 5,000. `tools/soak.py`: 20 computers, random work, 20% dropped requests, 37 runs in 7 minutes, no lost or doubled records, memory flat (36 to 42 MB) | done for minutes; **the 48-hour run is yours to start** (`python tools/soak.py 2880 20` on a spare computer) |
| 7.3 Production Cloudflare | `docs/PRODUCTION-SETUP.md`, `cloud/wrangler.production.example.jsonc`, nightly backup schedule, the free-limit watch, tools honour `LBC_OWNER_TOKEN_FILE` for a separate production token | **needs your account and domain** |
| 7.4 Restore drills | `tools/d1_backup.py` + `tools/d1_restore.py`, server "epoch", owner-controlled recovery window and "Re-send all my data" on each computer; computer restore screen (Phase 5); replacing a computer (runbook drill A). Automated: a server database is thrown away, rebuilt from a backup taken earlier, the computers bring back everything the backup lacked, no duplicates, existing rows never overwritten | done, tested (`test_recovery.py`) |
| 7.5 Installer | the Windows build now installs, runs the installed program, installs **again over itself** and checks the data survived (`--make-test-data` / `--check-test-data`); the self-test guards bundled upgrades and fonts | runs in CI on a real Windows runner; a clean-Windows-user test is **yours** (no Windows machine here) |
| 7.6 Documentation | `INSTALLATION-GUIDE`, `RUNBOOK`, `USER-GUIDES` (per role), `OFFLINE-CARD`, `PILOT-AGREEMENT-CHECKLIST`, `PRODUCTION-SETUP`, `SECURITY-CHECKLIST`, `GAP-REPORT` | done |
| 7.7 Training kit | `docs/TRAINING-KIT.md` (two sessions) and practice data: `python tools/demo.py --training` | done |
| 7.8 Nairobi setup data | `tools/setup_company.py` + `docs/nairobi-setup.example.json` (company, branch, staff, trial, one-time codes); lists and the first rate are typed in the app on day one | done; **the real staff list and company details come from you** |
| 7.9 UAT | `docs/UAT-SCRIPT.md` (23 steps with sign-off) and the same script run by machine in `tests/test_uat_flow.py` | done; the company's own run is **theirs** |
| 7.10 Go-live checklist and cutover | `docs/GO-LIVE-CHECKLIST.md` | done |
| Review of what is missing | `docs/GAP-REPORT.md`; and four acceptance tests from the specification that were only partly met are now met: T13 (lock while offline), T14 (server restore), 9.3 (7-day offline sign-in), T16 (soak with 20 computers, for minutes) | done |
| One command to check everything | `python tools/check_all.py` | done |

**Gate G3 (your written approval of the readiness review) is not passed**: items marked "yours" above must be done first (production account and domain, a real Windows computer, printers, the 48-hour soak, training and the company's UAT, the pilot agreement).
