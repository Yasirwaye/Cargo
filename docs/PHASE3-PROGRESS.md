# Phase 3: printing - progress

| Item | What exists |
|---|---|
| 3.1 Page engine in mm, bundled fonts | `printing/sheet.py`: everything is drawn in millimetres; bars and QR modules are whole printer dots; DejaVu Sans (and Bold) are bundled (licence in `licenses/`), so every computer prints the same letters. The design is scaled to the real paper and centred. |
| 3.2 4x6 label per package | Code 128 + QR (the QR and the bars hold the package reference only, never a name or a phone number), "P 1 / 3", fragile mark, carrier, tracking, weight, size. **Master label** for the whole shipment. Print all labels or tick some. |
| 3.3 A4 documents | Consignment note (customer copy + office copy, terms text editable), receipt (shows the rate, the converted amount and the change given), invoice, manifest (pages of 24 shipments, handover block with signature lines) |
| 3.4 PDF for every document | Choose "Save as a PDF file" instead of a printer. Page size is exactly 100 x 150 mm or A4; text is real text. |
| 3.5 Print history | Every print and failure is recorded and shared between computers, with the exact snapshot. First print = original; later prints = REPRINT: a reason is required, the page is marked REPRINT n, and it is drawn from the saved copy (or from current details if chosen). Labels of a set can be reprinted singly. |
| 3.6 Printer settings | Per document type: printer and the paper sizes the driver lists; label roll size; test page (frame, ruler, barcode, QR); a failed print is kept and can be retried. Terminal tool: `python -m printing.cli` |

Tests: `tests/test_printing.py` (17; every label decoded with a barcode reader at 203, 300 and 600 dpi, 63 of 63; master label; long names; scaling to 4x6 inch paper; PDF page counts and sizes; reprint rules; failed print and retry), `tests/test_printing_sync.py` (3; two PCs and the real Worker), `tests/test_printing_screens.py` (4; screenshots).

## Found and fixed on the way

- **The installer did not contain the database upgrades.** `build_executable.py` bundled `database/*.sql` but not `database/upgrades/*.sql`, so a packaged app would have created the first database version: no exchange rates, lists, cash exchanges, manifests or print history. The CI self-test did not notice. Fixed, and the self-test and bundle check now fail if the schema version or those tables are missing, and if the fonts do not load or a label does not draw.
- Layout clean-up bug in Dispatch (buttons of the previous view stayed painted), fixed earlier in this branch.

## Still needs your printers (physical)

| Check | Why it cannot be done here |
|---|---|
| Print on your real label printer at the real roll size; adjust layout if needed | No printer connected; model and roll size not known yet |
| Scan the printed labels with three scanner apps, 20 out of 20 | The software check used a barcode reader on the drawn pages; a printed sticker can still be affected by print darkness and paper |
| Confirm the A4 wording (terms text, receipt and invoice wording) | Business decision |

Use `docs/PRINTING-SETUP.md`. Exit for the phase is your approval of the printed label and A4 pages.
