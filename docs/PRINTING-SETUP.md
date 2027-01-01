# Setting up printing on the real Windows laptop

Printing is tested here without a printer (every page is drawn, scanned back and written to PDF) and on the Windows CI machine (real Windows print system, a virtual PDF printer). What only you can check is your own printers.

1. Install the printers' Windows drivers as usual and print the driver's own test page.
2. Open the app as a manager: **Management > Printing settings...**
3. For *Package and master labels* choose the label printer. The second box lists **the paper sizes the driver itself offers** (for example `4x6in`). Leave it on "Exact document size" first; if the printer prints the label off-centre or scaled wrongly, pick the driver's 4x6 entry instead (the app scales the label to the paper and centres it).
4. Type the roll size under *Label roll size* (for example `100x150`, or `100x100` for a square sticker). The design is scaled to fit; the smaller the roll, the smaller the text.
5. Press **Print a test page** for each printer. You should see a frame just inside the edge on all four sides, a ruler along the top, a barcode and a QR code. If a side of the frame is missing the paper size or margins are wrong: choose another paper size.
6. Scan the test page's barcode and QR code with your phone (any scanner app): both read `LBC-TEST-0123456789`.
7. Save. Then print a real label set and an A4 consignment note from a shipment.

What to tell me afterwards: the printer models, the roll size, what the test page looked like, and whether the label layout needs changes. Windows' own "Microsoft Print to PDF" ignored a custom 100x150 page size in my earlier test; that is why the app offers the driver's own paper list and scales to fit.
