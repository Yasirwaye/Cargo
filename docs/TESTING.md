# Testing the whole system (from the terminal)

Everything runs on your Mac from the project folder. Nothing here changes your real company data.

```bash
cd ~/labuuh_cargo
source .venv/bin/activate
```

## 0. The two commands you need most

| What | Command |
|---|---|
| **Check everything at once** (~8 minutes; prints PASSED or FAILED for each part and a final line) | `python tools/check_all.py` |
| **Open the real app on this Mac** with a practice company, two windows (two computers) and 40 practice shipments | `python tools/demo.py --training` |

`python tools/demo.py --training` starts a private server on this Mac, makes "Demo Cargo Ltd" with five staff (Demo Owner, Demo Manager, Demo Counter, Demo Warehouse, Demo Accountant) and opens **two app windows**. The first time each person signs in they choose a PIN (for example 7391; 1234 and 0000 are refused). Close both windows to finish: everything is deleted. Useful extras: `--pcs 3` (three windows), `--empty` (no practice data). The phone page for the demo is `http://127.0.0.1:8788/view` (make a viewer first: Management > Phone viewers, with the Demo Manager).

Other ways to open it:
- `python app.py`: the real app with YOUR data folder (`~/.labuuh_cargo`) against the **test server**; it asks for a one-time code the first time (make one: `python tools/enrol_code.py --server https://labuuh-cargo-test.yasirwaye.workers.dev --company labuuh-test --label "My Mac"`).
- A second copy on the same Mac: `LBC_DATA_DIR=/tmp/pc2 LBC_MACHINE_ID=LBC-PC-ABCD-0002 python app.py`.

**Looks:** the program opens in the **white theme** (a warm white page, white cards, one yellow main button). The small **Dark theme / White theme** button at the top right switches and is remembered on that computer. New Shipment is now one calm column of six steps (sender, recipient, packages, what is inside, price, payment) with the total and the **Save shipment** button always visible at the bottom; the carrier/tracking and payment parts open only when you need them.

### What to try (a 30-minute manual test; the UAT script `docs/UAT-SCRIPT.md` has the full list)
1. Sign in as *Demo Counter* in window 1, register a shipment, pay more than it costs (see the change message), print the labels to a PDF, print them again (REPRINT needs a reason).
2. In window 2 as *Demo Warehouse*: the shipment appears within a minute. Operations > Receive > Weigh and pack. Dispatch > New manifest > add > Seal > Hand over (type a wrong count first). Try to edit the carrier: locked.
3. As *Demo Manager*: unlock with a reason; Reports (all six, export one to CSV); Review; Management > Staff, Company details, Printing settings (test page), Activity log, Computers, Phone viewers, Back up now, Restore.
4. *Demo Counter* Day closing: count each currency; a *different* person approves (Demo Manager).
5. **Offline** cannot be tried in the demo (both windows talk to a server on this same Mac, so switching Wi-Fi off changes nothing). Try it with the real app against the test server (`python app.py`): turn Wi-Fi off, register a shipment ("Offline, 1 waiting"), turn Wi-Fi on ("Synced"). The automated tests cut the connection thousands of times (`tools/soak.py`).

## Installing and testing on Windows (after this Mac test)
1. Open `https://github.com/Yasirwaye/Cargo/actions`, click the newest green **Build installer** run, download the artifact **LabuuhCargo-Windows-installer** (a zip), unzip it, copy `LabuuhCargo-Setup-0.1.0.exe` to the Windows computer (USB stick or email to yourself).
2. Run it. Windows shows "Windows protected your PC" (the program is not code-signed yet): **More info > Run anyway**.
3. Make a one-time code on this Mac: `python tools/enrol_code.py --server https://labuuh-cargo-test.yasirwaye.workers.dev --company labuuh-test --label "Windows laptop"`. Open **Labuuh Cargo** on Windows, leave the server address, type the code.
4. The test company's staff are "Test ..." people (no PINs yet: each chooses a PIN at first sign-in). Follow `docs/UAT-SCRIPT.md`, printing to "Microsoft Print to PDF" if no real printer is attached.
5. On Windows also check: the program survives closing and reopening with the data intact; the printers list shows your printers (Management > Printing settings); the phone page opens at `https://labuuh-cargo-test.yasirwaye.workers.dev/view` with a viewer made in the app.

### The test server: sample data, the owner console, the phone page
`python tools/seed_test_server.py` puts sample staff (email + password, shown once), about 40 shipments and a phone viewer on the test server. `python tools/open_admin.py` copies your owner token and opens `/admin`: paste once, the browser remembers it. Phones open `/view` (viewer name and PIN from the seed tool; or make more in the console under Phones).

### The look and first run
`python tools/demo.py --training` opens the app; sign in with `owner@demo.test` and password `demo1234` (also manager@, counter@, warehouse@, accountant@). `python tools/enrol_code.py --server URL --company ID --save` writes `enrol.json` into `~/.labuuh_cargo`; then `python app.py` connects with no typing. The automated checks for these are in `tests/test_home_and_first_run.py`.

## 1. The automated tests

| What | Command | Takes | Should end with |
|---|---|---|---|
| Everything in the app (sync, money, shipments, manifests, screens, licence, owner dashboard) | `QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -t . -v` | ~2 min | `OK` (about 215 tests) |
| Only lists, cash exchange, manifests, lock | `QT_QPA_PLATFORM=offscreen python -m unittest tests.test_phase2b tests.test_phase2b_screens -v` | ~20 s | `OK` (23 tests) |
| Only Phase 4 (weigh and pack, holds, delivery, custody, day closing) | `QT_QPA_PLATFORM=offscreen python -m unittest tests.test_phase4 tests.test_phase4_screens -v` | ~25 s | `OK` (12 tests) |
| Only Phase 5 (reports checked against raw records, CSV files, staff, company details, activity log, restore, export) | `QT_QPA_PLATFORM=offscreen python -m unittest tests.test_reports tests.test_phase5 tests.test_phase5_screens -v` | ~30 s | `OK` (20 tests) |
| Security checklist (branch and company isolation, forged licences, limits, secrets, script injection) | `QT_QPA_PLATFORM=offscreen python -m unittest tests.test_security -v` | ~10 s | `OK` (11 tests) |
| Recovery: server restored from a backup, lock while offline, 7-day offline sign-in limit | `QT_QPA_PLATFORM=offscreen python -m unittest tests.test_recovery -v` | ~30 s | `OK` (6 tests) |
| The UAT script walked through by machine on two computers | `QT_QPA_PLATFORM=offscreen python -m unittest tests.test_uat_flow -v` | ~5 s | `OK` |
| Speed with 10,000 shipments | `python tools/perf.py 10000` | ~15 s | `All fast enough.` |
| A soak run: many computers, random work, a flaky network | `python tools/soak.py 10 20` (10 minutes, 20 computers) | as long as asked | `Soak finished: ... no lost or doubled records` |
| Only Phase 6 (phone viewer, viewer accounts, licence and feature switches, releases, minimum version, backup pages) | `QT_QPA_PLATFORM=offscreen python -m unittest tests.test_phase6 tests.test_phase6_screens -v` | ~50 s | `OK` (15 tests) |
| The phone page's own script against a fake browser | `node tests/js/viewer_page_smoke.js cloud/src/viewer.html` | 1 s | `viewer page smoke ok` |
| Invoices and attachments (numbering, void, photos, server checks, phone, export) | `QT_QPA_PLATFORM=offscreen python -m unittest tests.test_invoices tests.test_attachments tests.test_gaps_screens -v` | ~20 s | `OK` (15 tests) |
| Only printing: barcodes scanned back from the rendered pages, PDFs, reprints, history, screens | `QT_QPA_PLATFORM=offscreen python -m unittest tests.test_printing tests.test_printing_sync tests.test_printing_screens -v` | ~30 s | `OK` (24 tests) |
| The Phase 0 prototype | `python -m unittest discover -s phase0 -t . -p "test_*.py"` | ~1 min | `OK` (53 tests) |
| The local database and the cloud database have the same shape | `python tools/build_cloud_schema.py --check` | 1 s | no output, exit 0 |
| The packaged program starts (what the installer build runs) | `python app.py --selftest` | 3 s | one line of JSON with `"selftest": "ok"` |

The tests start the real Worker on your computer (a throw-away database each time) and use real signed requests, so they are not mocks. Screenshots of every screen are saved in `tests/_work/screens/`.

## 2. Try the real app: two computers on one laptop

```bash
python tools/demo.py
```

This starts a local server, makes a demo company ("Demo Cargo Ltd", Nairobi) with five staff, adds four sample shipments, and opens **two app windows**, each pretending to be a different computer at the same branch. Close both windows to finish; everything is deleted.

* First sign-in of each person asks them to choose a PIN (easy ones such as 1234 or 0000 are refused, use something like 7391).
* Staff: Demo Owner, Demo Manager, Demo Counter, Demo Warehouse, Demo Accountant.
* `python tools/demo.py --pcs 3` opens three windows; `--empty` skips the sample shipments.
* Changes appear in the other window within a minute, or press **Sync now** in Management (managers only) / wait for the header to say "Synced".

### A 15-minute tour

1. **Lists** (window 1, sign in as *Demo Manager*): Management > *Edit the lists...* > add carrier "TNT", hide "DPD", add a content category "Furniture" with the warning "Check the size limits". In window 2 (as *Demo Counter*) open New Shipment: TNT is offered, DPD is not, and choosing Furniture shows the warning. A counter has no Management tab, so cannot edit the lists.
2. **Change given back** (window 2, Counter): Shipments > open the first shipment (KES 4,500 owed) > *Add payment* > type 5000. The box says "More than the balance. Give back KES 500.00." Save: the balance is 0 and the shipment shows "Change given back: KES 500.00". Then try a second shipment in dollars: the rate is 129.5, so USD 40 (KES 5,180) against KES 4,500 gives back KES 680.00; pick "Give the change in USD" to hand back dollars instead (USD 5.25).
3. **Currency swap** (window 1, Manager): Management > *Record a currency swap...* > received USD 100, paid out KES 12,950. The rate (129.50) is worked out and listed under *Cash exchanges*. Sign in as the Counter and you will not find the button (the Accountant does, on the Balances tab).
4. **Manifest and handover** (window 1, *Demo Warehouse*): Dispatch > *New manifest...* > DHL > select it > *Add to manifest* (the two packed DHL shipments are offered; the Aramex one is not, because a manifest is for one carrier) > *Seal the manifest*. Both shipments now say "On manifest" and their carrier/weights are frozen. In window 2 the same manifest appears. *Hand over to the carrier...*: type 5 parcels counted and you are told the count does not match; type 2 and a driver name and it is recorded.
5. **The lock** (either window, open a handed-over shipment): a "LOCKED since the handover" notice, and the carrier and package buttons are greyed out. As *Demo Manager*: *Unlock (manager)...* asks for a reason; then the carrier can be corrected, and *Lock again* locks it.
6. **Two computers disagree**: make two draft DHL manifests (one in each window), add the same shipment to each before either window has synced. The second one to reach the server is refused, *Management* lists why under "Changes that could not be saved", and that window's manifest is put back to the server's version.

### Phase 4 tour (in the demo app)

7. **Weigh and pack** (*Demo Warehouse*): Operations tab. The board lists what waits where; pick the registered shipment without a carrier > *Receive at the branch* > *Weigh and pack...*: type the real weights (a zero is refused), packaging and a note > *Mark as packed*. The other window shows the new weights.
8. **Hold and problems**: *Put on hold...* refuses an empty reason. A parcel that has been in one step for 5 days or more is marked `!` in the Days column.
9. **Delivery and custody**: after a manifest is handed over (step 4), open it in Operations: *Tracking update: in transit...*, then *Confirm delivery...* (receiver name required, the date cannot be in the future). The panel "Who had it, and when" shows every step with the person's name; pick a single package to see its own trail (manifest, handover).
10. **Day closing** (*Demo Counter*): Day closing tab. Each currency shows what should be in the drawer (cash only, minus change given, plus swaps). Type the counted cash; a difference needs a reason. Then in the other window sign in as *Demo Manager*: *Approve selected...* or *Reject selected...* (a rejection needs a reason, and the day can then be counted again). A manager cannot approve their own count; the owner can.

### Phase 5 tour (in the demo app)

11. **Reports** (*Demo Manager*, Reports tab): pick each of the seven reports (the last is Invoices, issued and voided); the dates default to today. *Shipments by...* has a by status / carrier / destination choice. Every amount sits in its own currency (columns or a Currency column): KES and USD are never added together. *Export CSV...* writes a spreadsheet file; open it in Numbers or Excel. The *Demo Accountant* sees five reports (no *Staff activity*); the counter and warehouse have no Reports tab.
12. **People and company** (Management): *Staff and roles...* add someone (you are shown their temporary PIN), change a role, switch a person off (you cannot change yourself, and only an owner can touch an owner). *Company and branch details...* sets the name, address, phone and a footer line, which appear on printed A4 pages (print an invoice to see them) on every computer.
13. **Computers and activity**: *Computers at this branch...* lists every PC with version and last sync. *Activity log...* shows who did what on which computer (filter by money, shipments, staff, cash counts, printing). *Check for updates* asks the server for the newest version.
14. **Restore**: *Restore a backup...* lists the backups; choose one, type RESTORE. A safety copy of the current data is made first and the program closes; open it again and it catches up from the other computer. (Use *Back up now* first if you want to try it safely.)

### Phase 6: your phone and the platform

15. **Phone viewer**: in the demo app as *Demo Manager*: Management > *Phone viewers...* > add "Test Boss" with PIN 482913. The demo server only exists on this Mac, so open `http://127.0.0.1:8788/view` in the Mac's browser (narrow the window to phone width) and sign in with the login name shown. Tabs: *Today* (money received and change per currency, owed per currency, shipments by status), *Find*, *Status*, *Owed*, *Computers*; tap a shipment for its timeline, manifest, handover and delivery. The page signs out by itself and can only read.
   On your real phone, use the deployed test server: `https://labuuh-cargo-test.yasirwaye.workers.dev/view` with a viewer made on the owner dashboard (`/admin`, section *Phone viewers*).
16. **Owner dashboard** (`/admin`, your owner token): *Company controls* shows each company's paid-until date and has *Extend all*, *Lock all*, *Unlock all*, lock level, grace days and the feature switches (phone viewer, reports). Lock a company and watch the phone page show a banner (level A) or refuse (level B), and the app go read-only within a minute. *PIN reset log*, *Download company data*, *Back up the WHOLE database*, *Program releases*.
17. **Releases** (on your Mac): `python tools/release.py sign Setup.exe --version 0.2.0 --url https://github.com/.../Setup.exe --notes "What changed"` writes a signed `.release` file; `python tools/release.py publish Setup.exe.release --server https://labuuh-cargo-test.yasirwaye.workers.dev` publishes it; the app's *Check for updates* then offers to download it and checks its SHA-256 before you can run it. `python tools/release.py minimum 0.2.0 --server ...` makes older programs stop sending changes (their data is safe; the header says "Update needed").
18. **Backup of the server database**: `python tools/d1_backup.py https://labuuh-cargo-test.yasirwaye.workers.dev` saves every table of every company to one JSON file.

### Invoices, photos and files (in the demo app)
19. **Invoice** (*Demo Counter*, Shipments > a shipment > Print > **Invoice...**): confirm; it gets `INV-NBO-2027-...` and opens the print box (choose "Save as a PDF file..."). Press Invoice again: the same invoice, not a new number. Sign in as *Demo Manager*, open the shipment, **Void the invoice...** (a reason is required): the list shows "VOIDED invoice"; print it again: the page says VOIDED with the reason. Invoice again: a new number. Reports > Invoices shows both.
20. **Photos and files**: on a shipment, *Photos and files* > **Attach a file...** (any picture from your Mac; it is shrunk automatically) > *View selected*. In Operations, **Confirm delivery...** has *Attach a photo or screenshot of the delivery*. In the other window the file appears within a minute. On the phone page the shipment shows "Photos and files" with *Show photo*.

## 2b. Look at the printed pages without a printer

```bash
python -m printing.cli --sample label --pdf label.pdf        # 3 sample 100 x 150 mm labels, one page each
python -m printing.cli --sample note --pdf note.pdf          # consignment note, 2 copies (customer and office)
python -m printing.cli --sample receipt --pdf receipt.pdf    # also: invoice, manifest, master
python -m printing.cli --sample label --png label.png --reprint     # a picture, with the REPRINT mark
open label.pdf note.pdf receipt.pdf
python tools/pdf_info.py label.pdf note.pdf                  # page count and page size in mm
```

In the demo app (`python tools/demo.py`), open a shipment: the **Print** panel has *Labels..., Master label..., Consignment note..., Invoice..., Receipt of selected payment...*. Choose "Save as a PDF file...". Print the same thing twice: the second time says it is a REPRINT, asks for a reason, marks the page and draws it from the saved copy. *Management > Print history...* lists every print (also those from the other window) with *Reprint selected* and *Try the failed print again*. *Management > Printing settings...* chooses the printer and paper per document type, the label roll size, and prints a test page.

## 3. Check the deployed test server (internet needed)

```bash
python tools/cloud_measure.py https://labuuh-cargo-test.yasirwaye.workers.dev --smoke
```

Makes a throw-away company on the real Cloudflare test server, runs a lists/payment-with-change/manifest/handover/lock scenario between two PCs, prints `PASS`/`FAIL` lines, and deletes the company afterwards. If your network resets a connection, wait a minute and run it again.

## 4. The app against the deployed test server

```bash
python app.py
```

Uses `https://labuuh-cargo-test.yasirwaye.workers.dev` and your own data folder `~/.labuuh_cargo`. The test company's one-time enrolment code is in your notes (it is not stored in this repository). To run a second copy on the same Mac use a separate folder: `LBC_DATA_DIR=/tmp/pc2 LBC_MACHINE_ID=LBC-PC-ABCD-0002 python app.py`.

## 5. When something fails

* `tests/_work/screens/*.png` show what each screen looked like.
* A test that cannot start the Worker usually means an old one is still running: `pkill -f workerd` and try again.
* The app's own log is in `~/.labuuh_cargo/app.log` (or the `LBC_DATA_DIR` you used).
