# Installation guide: setting up Labuuh Cargo at a branch

For the person installing (you, or the company's IT helper). Allow about 30 minutes for the first computer and 10 for each next one.

## Before you go

1. On your Mac, make the company on the server (you keep the owner token):
   `python tools/setup_company.py company.json --server https://YOUR-SERVER` (copy `docs/nairobi-setup.example.json`, put the real staff in). It prints **one-time codes**, one per computer. Write them down; they work once and expire in 7 days.
2. Download the installer (`LabuuhCargo-Windows-installer` from the GitHub "Build installer" run, or the address in a signed release) onto a USB stick. Also take the printer drivers.
3. Tell the manager to bring the printers' model names and the roll size of the label printer.

## On each Windows computer

1. Run `LabuuhCargo-setup.exe`. Windows may say "Windows protected your PC" (the program is not code-signed yet): choose **More info > Run anyway**. Accept the default folder.
2. Open **Labuuh Cargo**. **Nothing to type if you made an `enrol.json`** (`python tools/enrol_code.py ... --file <folder>` writes it; put it beside `LabuuhCargo-setup.exe` before installing, or in `C:\ProgramData\LabuuhCargo`): the computer connects itself. Without the file the program asks for the server address (already filled in) and the **one-time code**; type or paste it. The file is used once and removed. The first sync fetches the staff list.
3. The first screen is the **sign-in page**: email and password (the eye button shows what you type). On a new company the first person presses **Create an account**: the first account becomes the **owner**. Everyone else can also create an account, but stays *waiting* until the owner or a manager presses **Approve** on the Staff page; nobody can make themselves an owner. A manager can also add a person (email + role) and gets a temporary password to hand over; the person must change it at first sign-in. On a computer used by one person they can tick **Keep me signed in on this computer (12 hours)**: the program then opens straight into Home. Signing out turns it off.
4. Check the clock: the date and time must be right (the program tells you if not).
5. Windows: **Settings > Bluetooth & devices > Printers**: install the label printer and the A4 printer and print the driver's own test page.

## First-day setup, as the manager (Management tab)

1. **Company and branch details**: name, address, phone, a footer line (printed on every A4 page).
2. **Printing settings**: choose the printer and paper for labels, the consignment note, receipts, invoices and manifests. For the label printer choose the paper size the driver offers (for example 4x6in) and type the roll size. Press **Print a test page** for each printer: you should see a frame on all four sides, a ruler and two codes. Scan the codes with a phone.
3. **Edit the lists**: carriers, content categories (with warnings), payment methods, packaging types.
4. **Exchange rate**: type today's USD to KES rate (every morning).
5. **Staff and roles**: check the list; add anyone missing.
6. **Phone viewers**: make one for the owner (and anyone who should look from a phone).
7. **Back up now** once, and note where backups are kept (`Management > This computer`).

## Checks before you leave

- A test shipment: register it, take a payment, print the labels, print the consignment note. Cancel it afterwards (Shipments tab > Record this step > Cancelled, with a reason).
- Sync: the header says "Synced HH:MM". On the second computer the test shipment appears within a minute.
- Unplug the network cable on one computer, register a shipment, plug it back: "Offline, 1 waiting" then "Synced".
- The owner opens the phone page and sees the test shipment.
- Show the manager the **offline card** (`docs/OFFLINE-CARD.md`) and leave it at the counter.

## If something goes wrong

| Symptom | What to do |
|---|---|
| "Check this computer's date and time" | fix the Windows clock and time zone (Nairobi, UTC+3) |
| Code refused | codes work once and for 7 days; make a new one (`tools/setup_company.py` is for the first time; for more computers use the dashboard, "Register a new computer") |
| No staff list on sign-in | connect to the internet and press **Reload staff list** |
| A label prints off-centre or scaled | Management > Printing settings: choose the driver's own paper size instead of "Exact", and type the correct roll size; print the test page again |
| Program says "Update needed" | install the newest installer; nothing is lost |
