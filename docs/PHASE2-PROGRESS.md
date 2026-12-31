# Phase 2 (Shipments and payments): progress

Branch `phase2`. 111 tests pass on the Mac (90 from Phase 1 plus 21 new); CI on Windows and Linux runs them on every push.

## Built

| Plan item | What exists |
|---|---|
| 2.1 Customers | Create, search, edit; a phone number typed in any form (`0700...`, `+254 700...`) is recognised, so a duplicate is warned about before it is made; only the roles allowed by the server can create |
| 2.3 New Shipment | One page: sender (search or new), recipient, packages with real and volume weight, contents with a restricted-goods reminder, carrier left empty until booked, charges in KES (default) or USD, optional payment. Everything is saved in ONE transaction with its changes queued, so a crash cannot leave half a shipment |
| 2.4 Numbers | `LBC-NBO-2027-000123`, packages `-P01`, receipts `RCT-NBO-2027-000045`, all from this PC's offline blocks (shipments and receipts have separate blocks) |
| 2.5 Status | Steps come from the shared rules; the page offers only the allowed next steps; a wrong step (from tests or another PC) is kept and flagged. Timeline shows who and when, with the server's "registered" step shown at once |
| 2.6 Payments | Cash, M-Pesa, bank transfer, card; receipts; paying in the other currency needs today's rate, which is stored with the converted amount (rounded once, half up, never recalculated); overpayment refused; reversal by a manager or accountant with a reason; payments are never edited |
| 2.7 Balances | Totals per currency (KES and USD are never added together); list of who owes what; open a shipment from it |
| 2.8 Review | A manager decides: accept the held value (it is applied on the server and reaches every PC), keep things as they are, or confirm a flagged step. A counter never sees the page |
| 2.9 Permissions | Checked first on the PC (clear message) and again by the server |

## Not yet built in Phase 2 (carry-over)

| Item | Note |
|---|---|
| Daily exchange-rate table | The rate is typed with each payment and remembered as the default. A manager-set daily rate that every PC shares comes with the reference-data screens (Phase 5). |
| Editing the lists (carriers, categories, payment methods) | Fixed defaults for the pilot; admin screens in Phase 5. |
| Cash exchange record (change given in the other currency) | Not built; belongs with day closing (Phase 4). |
| Edit a package's weight or add a package after saving | The logic exists (`update_package`); there is no screen yet. |
| Edit shipment notes | The field is saved; there is no edit control yet. |
| Duplicate-customer review items | A duplicate number is warned about when typing; the server does not create review items for it. |
| Printing (receipt, label, A4 note) | Phase 3 |

## Findings made while building it

- **A stale screen:** after taking a payment the detail panel kept the old figures, because selecting an already-selected row does not redraw it. Fixed; the panel is redrawn explicitly.
- **A real first-run gap (Phase 1):** a newly enrolled PC had no staff list until its first sync, so sign-in was empty. The app now fetches it before the first sign-in, and sign-in has a "Reload staff list" button.
- **PCs could drift apart (Phase 1):** when the server refused, held or flagged a change, the PC kept showing what it had assumed. PCs now fetch the server's version of every such row. Found by the simulation, fixed, and covered by tests.
