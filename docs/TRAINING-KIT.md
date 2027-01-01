# Training kit: two sessions on practice data

**Practice data:** run `python tools/demo.py --training --pcs 2` on your Mac to try the sessions yourself, or make a **test company** on the test server (`tools/setup_company.py`) and install the program on the company's computers pointing at it. Never train on the live company. The training setup contains 40 made-up shipments in every state (registered, packed, on a manifest, with the carrier, delivered, on hold, unpaid in KES and USD), so every screen has something to show.

## Session 1: counter and warehouse (about 2 hours)
1. (10 min) The big picture: one shipment's life, from the counter to delivery; what "offline" means; the header.
2. (20 min) Counter: sign-in, register a shipment (sender, recipient, packages, charges), payment, change, USD. Each person registers three shipments.
3. (15 min) Printing: labels, consignment note, receipt, a REPRINT on purpose.
4. (25 min) Warehouse: receive, weigh and pack (real weights), holds and problems (reasons), tracking updates.
5. (25 min) Dispatch: manifest for one carrier, seal, count, hand over; the lock; what to do when something was wrong (ask a manager).
6. (10 min) Delivery confirmation and the custody list.
7. (15 min) The offline card: practice with the network unplugged, then reconnect.
Check: each person passes UAT steps 1 to 13 alone.

## Session 2: manager and accountant (about 2 hours)
1. (15 min) Balances, payments and reversals; KES and USD are never added; the exchange rate each morning.
2. (20 min) Day closing: count, differences, approval, rejection and recount; the cash reconciliation report.
3. (20 min) Reports: the seven reports and CSV export; reading the numbers.
4. (20 min) Review centre: conflicts and flagged steps; unlocking a handed-over shipment.
5. (25 min) Management: staff and roles, lists, company details, printers and test pages, backups and restore, the activity log, phone viewers.
6. (20 min) Problems: a failing computer (save unsent changes), a lost computer (switch off), a forgotten PIN (ask the supplier), locked for non-payment (what it looks like, that data is safe).
Check: each person passes UAT steps 14 to 23.

## Hand-outs
`docs/USER-GUIDES.md`, `docs/OFFLINE-CARD.md` (print and stick at the counter), the supplier's phone number.
