# Phase 5: reports and admin - progress

| Item | What exists |
|---|---|
| 5.1 Six reports, each with CSV export | **Reports tab.** Daily summary; shipments by status / carrier / destination; revenue and cash by currency; outstanding balances; cash reconciliation (expected vs counted per day and currency, and days never closed); staff activity. Days are East Africa days. KES and USD are never added: every amount is in a currency column or has a Currency column. *Export CSV* writes a UTF-8 spreadsheet file with plain numbers (1500.00). Who may open what: owner and manager all six, accountant five (not staff activity), counter and warehouse none (the server's role list is in `cloud/rules.json`, `report_roles`). |
| 5.2 Management finished | *Staff and roles* (add with a temporary PIN, change role, switch off and on; only an owner makes or touches an owner; nobody changes themselves; there is always one active owner; the server enforces the same). *Computers at this branch* (from the server: version, last sync). *Restore a backup* (the missing Gate-2 carry-over B: choose a backup, type RESTORE, a safety copy is made first). *Check for updates* (tells you if a newer or minimum version exists; the real signed update tooling is Phase 6.5). Printers and *Export all my data* were already there. |
| 5.3 Activity log | *Activity log...* reads the server's audit trail: time, person and role, what, details (amount, reason, ...), which computer. Filters for money, shipments, staff and PINs, cash counts, printing, manifests. PINs and hashes are never written to it. Every accepted change is audited by the server, including reversals, PIN changes, unlocks, rate changes and day-count approvals. |
| 5.4 Company and branch details | *Company and branch details...*: name as printed, address, phone, email and a footer line; shared by all computers of the branch (new cloud/database upgrade 6) and printed on every A4 document. |
| 5.5 Full export | *Export all my data* (CSV of every shared table, PIN verifiers left out, plus `export_info.txt` with row counts). It works in every licence state, including locked. A test exports and reads every file back and compares it with the database (including commas, quotes and line breaks in names). There are no attachments yet (no delivery photos), so nothing else to include. |

Tests: `tests/test_reports.py` (9: each report's totals are compared with independent sums of the raw records per currency, CSV files are read back, role access), `tests/test_phase5.py` (7), `tests/test_phase5_screens.py` (4, screenshots). Also run against the deployed test server (`tools/cloud_measure.py --smoke`).

## Found on the way

- Touching the bundled fonts before the Qt application exists made Python crash outright (a segmentation fault, no message). The printing code now refuses with a clear error instead; the app itself always has the application object, so staff could not hit it.
- The activity log first showed "status: disabled (disabled)": the change's own `status` field overwrote the result of the change. Fixed by keeping the result under its own name.

## Limits

- The activity log and the computers list come from the server, so they need the internet.
- Reports are worked out from this computer's own copy of the data; a computer that has not synced recently shows less. The header's sync state says how fresh it is.
- No PDF version of the reports yet (CSV only, as planned).

*Update: a seventh report, Invoices (issued and voided), was added with the invoice work; the accountant sees six of the seven.*
