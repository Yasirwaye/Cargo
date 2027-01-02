# Go-live checklist and cutover plan

Go-live is not announced until every box in sections A to D is ticked and you have approved in writing.

## A. System (you)
- [ ] All automated checks pass: `python tools/check_all.py` (the last line says everything passed)
- [ ] CI is green on the release candidate commit (Windows and Linux) and the installer was built from it
- [ ] Production Cloudflare set up (`docs/PRODUCTION-SETUP.md`), smoke test passes against the production address
- [ ] Nightly server backup is running and one restore drill was done from a real backup file (`docs/RUNBOOK.md`, drill C)
- [ ] Keys backed up (`python tools/backup_keys.py backup` + check), the file is somewhere other than this Mac
- [ ] The production installer points at the production address; signed release published; minimum version set only after the company is on the latest
- [ ] Support phone number set on the server (`SUPPORT_PHONE`)

## B. Company data (you and the manager)
- [ ] Company, branch NBO, staff and roles created; everyone signed in with their email and chose a password
- [ ] Lists entered (carriers, categories, payment methods); company details and footer entered; first exchange rate typed
- [ ] Printers installed; test pages checked (frame on all sides, codes scan); label roll size right; one real label printed and stuck on a parcel
- [ ] Owner's phone viewer works on the owner's phone

## C. People
- [ ] Both training sessions done; UAT script (`docs/UAT-SCRIPT.md`) passed and signed
- [ ] Offline card stuck up at the counter; manager knows the save-unsent-changes steps
- [ ] Pilot agreement signed (`docs/PILOT-AGREEMENT-CHECKLIST.md`), trial length and success criteria written down

## D. Physical (on the real hardware)
- [ ] The installer ran on each company computer (clean Windows user), the program starts, enrols and syncs
- [ ] Two computers share a shipment within a minute; unplug and reconnect test passed on the real network
- [ ] A day of dummy shipments was closed and approved

## Cutover plan (day 0)
1. Before opening: sync both computers; manager checks the exchange rate and opens Reports > Daily summary (empty).
2. Opening balance: if the company starts mid-stream, enter only **new** shipments; keep the old system or book for old shipments until they finish (do not re-type history).
3. First day: you are on site or on the phone; every shipment is also written in the old book as a backup.
4. Evening: count the cash (Day closing), approve, export the day's report to CSV and compare with the book. Differences are written down, not ignored.
5. Day 2 to 5: same, with the book only for checking. From day 6 the book stops if the numbers matched every day.
6. Week 2: restore drill on a company computer (drill B) and check the nightly server backup is arriving.
7. Weekly for the trial: review the activity log, refused changes and Review items with the manager.

## Rollback
The company's old way of working keeps running in parallel for the first five days. If the system fails badly: switch the computers to read-only (lock level A on the dashboard) and export the data (Management > Export all my data); nothing is deleted by locking.
