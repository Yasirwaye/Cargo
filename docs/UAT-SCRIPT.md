# User acceptance test (UAT) script: to be run by the company's own staff on TEST data

Use the training setup (`python tools/demo.py --training`, or a test company on the test server), never the live company. Two computers, one phone. One person reads each step aloud, another performs it; tick every box, write what actually happened in the last column, and sign at the end.

| # | Who | Step | Expected | OK? | Notes |
|---|---|---|---|---|---|
| 1 | Counter | Sign in with own name and PIN; set a new PIN if asked | Sign-in works; wrong PIN is refused; three wrong PINs make a 30-second wait | | |
| 2 | Counter | **Register** a shipment: new customer, recipient in Somalia, two packages with weights, freight KES 4,500 | Reference `LBC-NBO-2027-......` is shown; the shipment is in the list | | |
| 3 | Counter | **Pay** KES 5,000 cash (more than due) | The screen says give back KES 500; the balance is 0 | | |
| 4 | Counter | Register a second shipment in USD and pay part in KES (the rate is on screen) | The payment shows the rate used; the balance is right in USD | | |
| 5 | Counter | **Print** the labels, the consignment note and the receipt (or save as PDF) | Labels: one per package, "P 1 / 2"; the codes scan on a phone | | |
| 5b | Counter | **Invoice...** on the shipment: confirm "Issue an invoice"; print it | A number `INV-NBO-2027-......` is shown on the page; pressing Invoice again prints the same one (no second number) | | |
| 6 | Counter | Print the same labels again | It says REPRINT, asks for a reason, and the page is marked REPRINT | | |
| 7 | Warehouse (other computer) | The shipment appears within a minute; **Receive**, then **Weigh and pack** with real weights and a packaging note | Status Packed; the counter's computer shows the new weights | | |
| 8 | Counter | Book on the carrier's website (pretend): type the carrier and tracking number | Saved | | |
| 9 | Warehouse | **Dispatch**: new manifest for that carrier, add the shipment, seal, hand over (type a wrong parcel count first, then the right one, and a driver name) | The wrong count is refused; after handover the shipment says "With carrier" and is LOCKED | | |
| 10 | Counter | Try to change the carrier of the handed-over shipment | Refused: locked | | |
| 11 | Manager | Unlock it with a reason, correct the tracking number | Works; the reason is in the activity log | | |
| 12 | Warehouse | Tracking update "in transit"; then **Confirm delivery** with the receiver's name and **attach a photo or screenshot** of the delivery | Status Delivered; the custody list shows every step with names | | |
| 13 | Warehouse | Put a shipment **on hold** without a reason, then with one | The first is refused | | |
| 13b | Manager | **Void the invoice** with a reason, then issue a new one | The old one prints VOIDED with the reason; the new one has a NEW number; the balance did not change | | |
| 13c | Counter | On another computer open the shipment: *Photos and files* > View selected | The photo opens (it arrives within a minute); the phone page shows it with "Show photo" | | |
| 14 | Manager | Reverse one payment with a reason | The payment stays listed; a reversal is added; the balance is right | | |
| 15 | Counter | **Day closing**: count cash KES and USD; type a wrong amount | A reason is demanded for a difference | | |
| 16 | Manager | Approve the count | Approved; a count you made yourself cannot be approved by you | | |
| 17 | Manager | Reports: daily summary, balances, revenue and cash, cash reconciliation; export one to CSV and open it | The numbers match the screens; KES and USD are separate | | |
| 18 | Owner | Phone page: sign in, today's totals, find a shipment, open its timeline | Matches the computers; the page cannot change anything | | |
| 19 | Both computers | **Work offline**: unplug the network on computer 2; register a shipment on each computer; plug back in | Header says "Offline, 1 waiting" then "Synced"; both computers show both shipments, numbers do not clash | | |
| 20 | Both | Edit the same shipment's weight on both computers while one is offline | The manager gets a Review item and decides; nothing is lost | | |
| 21 | Manager | Management: add a staff member, change a role, print a test page, Back up now, Export all my data | Each works | | |
| 22 | Manager | Unplug a computer for a whole test day's work, then restart the computer | Work is still there; "waiting" count is right | | |
| 23 | Owner/you | Lock the company from the dashboard | Computers go read-only within a minute; the phone shows the banner; nothing is lost; unlock restores everything | | |

Result: all steps passed / these failed: ______________________________

Signed for the company: ______________________  Date: ____________  Signed for the supplier: ______________________
