# Trial agreement checklist (topics to settle in writing with the shipping company)

This is a list of what to decide, not legal advice. Have a lawyer read your final wording.

| Topic | Decide | Where the system already supports it |
|---|---|---|
| Parties, branch, start date | who signs, the Nairobi branch, go-live date | company and branch set up by `tools/setup_company.py` |
| Trial length and what "success" means | default 90 days from go-live; measurable criteria (for example: all daily shipments entered, day closing every day, balances match, no data loss) | trial end date per company (dashboard), reports to check |
| Price after the trial | about KES 4,000 to 5,000 per branch per month; payment date; what happens after a missed payment | `Extend all` after payment; grace days; lock level A (read-only) then B |
| What stops at non-payment | read-only after the grace period, then export-only; **data is never deleted** | lock levels and grace days on the dashboard |
| Who owns the data | the company owns its data; you own the software | "Export all my data" works in every state |
| Data you hold and for how long | customer names and phones, shipments, money records; retention after cancellation (for example 12 months, then deleted only on the owner's written request) | no automatic deletion exists; deletion is a manual owner action |
| Privacy and local law | Kenya's Data Protection Act: registration as a data processor, a privacy notice, customers' rights | labels carry no personal data in the codes |
| Support | hours, how to reach you, response time, what is included (installs, training, fixes) | support phone shown on a locked screen (`SUPPORT_PHONE`) |
| Updates | how and when new versions are installed; the company agrees to install required updates | signed releases and minimum version |
| Backups and recovery | daily local backups on each computer, nightly server backup by you; recovery time promise | runbook restore drills |
| Hardware and software the company provides | Windows computers, printers, internet; supported Windows versions | installation guide |
| What is not included | carrier integration, customs/tax, SMS, scanners, languages other than English | out-of-scope list |
| Liability and limits | caps on liability; the system does not replace the company's accounting | |
| Ending the trial | either side can stop; export handed over within N days; what happens to the server copy | dashboard export |
| Going to a second branch | only after approval and a signed subscription; the plan limit is raised by you | plan limit on the dashboard |
| Acceptance | who signs the UAT (`docs/UAT-SCRIPT.md`) | |
