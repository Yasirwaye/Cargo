# Security checklist (Phase 7.1): each item and the test that proves it

Run them all: `QT_QPA_PLATFORM=offscreen python -m unittest tests.test_security tests.test_cloud_auth tests.test_owner_licence_viewer tests.test_phase6 tests.test_recovery -v`

| Risk | Control | Test |
|---|---|---|
| Forged or edited licence | Licences are Ed25519-signed by your key; the app holds only the public key; a licence for another computer or with edited dates is invalid | `test_security.LicenceForgeryTests` |
| Clock tampering | the app remembers the latest moment it has seen; winding the date back does not unlock | `LicenceForgeryTests.test_winding_the_clock_back_does_not_unlock`, `test_owner_licence_viewer` (clock tests) |
| Someone pretending to be a computer | every request is signed with that computer's own key (DPAPI-protected on Windows); replays outside 5 minutes are refused | `test_cloud_auth` |
| PIN guessing | 3 wrong tries = 30 s, 5 = 5 min, remembered after a restart; easy PINs refused; PINs stored as salted PBKDF2 | `test_owner_licence_viewer.test_the_lockout_survives_closing_the_app`, `test_app_shell` |
| A staff member who is switched off still working offline | the server refuses their changes; after 7 days offline the computer refuses all sign-ins until it connects | `test_recovery.OfflineSignInTests` |
| Phone viewer writing | only GET routes; 28 routes x 4 write methods all refused; forged, expired, wrong-scope tokens refused; 15-minute tokens; 5 wrong PINs lock 15 minutes | `test_phase6.PhoneViewerTests` |
| One branch (or company) reaching another's data | every server lookup is limited to the computer's branch; a person of another branch cannot act through the computer; a company cannot touch another company | `test_security.IsolationTests` |
| Oversized or malformed input | 1 MB request limit, 50 changes per push, 5,000 characters per text, broken JSON is a clean 400 | `test_security.InputLimitTests` |
| Script injection into the pages | the phone page and dashboard never build HTML from data (no innerHTML etc.); the phone page has a strict content-security policy; text with scripts or SQL is stored as plain text | `test_security.RepositoryTests.test_the_pages_never_build_html_from_data`, `InputLimitTests` |
| Secrets in the repository | no keys, tokens or deploy settings are tracked; `.gitignore` covers them; scanned for key-looking values | `test_security.RepositoryTests` |
| Secrets handling in practice | signing key, owner token and viewer secret live only in your home folder (mode 600) and are backed up with `tools/backup_keys.py` (passphrase-protected); the tools read them themselves; nobody should paste them anywhere | runbook |
| Stolen laptop | the local database is encrypted; the key is protected by Windows DPAPI for that Windows user; a copied file is unreadable elsewhere | `test_database`, Windows CI (`docs/WINDOWS-TEST-RESULTS.md`) |
| Lost computer | switch the computer off on the dashboard: the server refuses it within 30 seconds | `test_cloud_auth` |
| Server database lost | logical backup + restore drill + recovery window | `test_recovery.RestoreDrill` |
| A bad update | releases are signed, the installer is checked against the signed SHA-256 before it can run; a minimum version can stop old programs | `test_phase6.OwnerPlatformTests` |

Accepted limits (honest): the trust boundary is the licensed computer, not a per-person server login (a tampered computer could claim another person's id; everything is audited and limited to its own branch); a viewer token or the owner token must be kept private like a password; the "minimum version" trusts the program's own version label.
