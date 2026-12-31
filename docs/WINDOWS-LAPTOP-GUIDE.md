> **Update:** most of what this guide asked for is now proven automatically on a real Windows machine (see `WINDOWS-TEST-RESULTS.md`):
> the encryption, crash and migration tests, the Windows key protection (including refusal for another account) and a packaged `.exe`.
> What still needs the laptop is only **section D (the real label printer, its paper sizes and phone scanning)** and a real power cut.
> You said you will test the `.exe` on the laptop when everything is built, so these wait until then.

# Phase 0 on your Windows laptop

This is everything the laptop must prove. Do the steps in order and keep the results.

## A. One-time setup (about 20 minutes)
1. Install **Python 3.11 (64-bit)** from python.org. On the first screen tick **"Add python.exe to PATH"**.
2. Copy the whole `labuuh_cargo` folder to the laptop (USB stick or AirDrop). **Do not copy** the `.venv` and `cloud/node_modules` folders inside it.
3. Open **PowerShell** in that folder and run:

       py -3.11 -m venv .venv
       .venv\Scripts\activate
       pip install -r requirements-phase0.txt PySide6-Essentials==6.10.2 zxing-cpp pypdf pillow

## B. Encryption, backup, crash and migration tests (P0-1, P0-2, P0-3)

       python -m unittest phase0.encryption.test_p0_1_encryption phase0.encryption.test_p0_2_recovery phase0.encryption.test_p0_3_migration -v

Expected: every test says `ok`, and the line `key protection backend = windows-dpapi` appears (on the Mac it says `dev-standin`).

## C. The key really is tied to one Windows user (P0-1, the part only Windows can prove)

       python -m phase0.encryption.dpapi_check create
       python -m phase0.encryption.dpapi_check open        (must say OPENED)

Restart the laptop, then run `open` again (must say OPENED). Then create a second Windows user (Settings > Accounts > Other users), sign in as that user, open PowerShell in the same folder and run `open`: **it must say REFUSED**. Tell me what it said.

## D. Printing (P0-7)
1. Plug in the label printer and install its Windows driver. In Windows: Settings > Bluetooth & devices > Printers & scanners. Write down the printer's **exact name** and its **brand and model**.
2. List the names the program sees:

       python -m phase0.printing.print_to_printer --list

3. Turn **Wi-Fi off**, then print three labels (use your own sticker size if it is not 100 x 150 mm, for example `--width 100 --height 100`):

       python -m phase0.printing.print_to_printer --label --printer "EXACT PRINTER NAME" --copies 3

4. Print the A4 test page on your normal printer (it draws a thin frame 5 mm inside the page edge, so you can see what the printer cuts off):

       python -m phase0.printing.print_to_printer --a4 --printer "EXACT A4 PRINTER NAME"

5. Scan each label's **barcode and QR** with three different phone scanner apps. Count how many scans out of 20 worked on each.
6. Take a photo of the printed label and A4 page and send them to me, together with: the printer model, the sticker size in mm (measure it), and what looked wrong.

## E. Send back the results
Copy `docs/phase0-results.jsonl` from the laptop and send it to me with your notes. It lists every measurement and which computer it came from.
