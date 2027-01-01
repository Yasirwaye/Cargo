# Phase 4: operations - progress

| Item | What exists |
|---|---|
| 4.1 Weigh and pack | Operations tab: *Receive at the branch*, then *Weigh and pack...*: the real weight and size of every package (zero weight refused), packaging type, packaging notes, then the shipment is Packed. The new weights are class-B fields, so two PCs that disagree go to a manager as before. |
| 4.2 Carrier details before a manifest | Done in Phase 2b: a shipment cannot go on a manifest without a carrier and tracking number, and the warehouse sees which packed shipments are missing them. |
| 4.3 Manifests and handover | Done in Phase 2b; the manifest prints (Phase 3). |
| 4.4 Custody | "Who had it, and when" on every parcel: each step with the person's name; per package: registered, received, packed, on manifest, manifested, handed over to (name, ID), in transit, delivered, delivery confirmed. **Parcels at the branch with age**: the board shows days in the current step and marks 5 days or more. |
| 4.5 Tracking updates and delivery confirmation | *Tracking update: in transit...* with a note; *Confirm delivery...* needs the receiver's name and a date that is not in the future; it is the only way to reach Delivered from the screens (and the server checks the shipment is really with the carrier). |
| 4.6 Exceptions and holds | Put on hold, report a problem, released, returned, lost and cancelled all need a reason (screen and server). Holds and problems are listed together on the board with the reason. |
| 4.7 Day closing | Day closing tab: per currency, what should be in the drawer (CASH only: received, minus reversals, minus change given, plus currency swaps in, minus out), the counted amount, the difference (a reason is required when it is not zero), a manager's approval (a manager cannot approve their own count; the owner can; a rejection needs a reason and the day can be counted again). **The server works the expected figure out again from its own records and that figure is the one kept**, so a payment another PC made but this one had not heard of is still included. |

Tests: `tests/test_phase4.py` (9; two PCs and the real Worker) and `tests/test_phase4_screens.py` (3, screenshots). Also run against the deployed test server (`tools/cloud_measure.py --smoke`).

## Decisions and limits

- **Delivery photo is not built.** The plan says "optional photo or screenshot stored locally and uploaded to R2 when online". That needs a second piece of cloud storage (R2) and an upload path; it is left for later so the free-tier budget and the design can be looked at first. The confirmation records who received it, the date and a note.
- **Closing a day does not lock it.** A payment made on a closed day (for example an offline PC that syncs late) still counts on the day it was made, and the closing figures are not re-done. Reports (Phase 5) will show the difference; a "late change after closing" warning can be added there.
- Manual steps: MANIFESTED and HANDED_TO_CARRIER only through a manifest; DELIVERED only through *Confirm delivery* on the screens. (An old or modified PC that sends a plain DELIVERED event is still accepted by the server but it is flagged for a manager if the step is out of order.)
- The new reason rule made the tests for holds and cancellations add a reason; no data changes.
