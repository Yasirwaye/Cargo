"""The layouts. Each one draws ONE page from a plain dictionary (the snapshot saved with the print), so a reprint is drawn from exactly the same content.

Page sizes are the DESIGN sizes in mm; the renderer scales a design to the real paper if they differ.
"""
from printing.sheet import Sheet

A4 = (210.0, 297.0)
LABEL = (100.0, 150.0)
LEFT, RIGHT = 15.0, 195.0
ROWS_PER_MANIFEST_PAGE = 24
NOTE_PACKAGE_ROWS = 10

DOC_TYPES = {
    "label": "Package labels",
    "master_label": "Master label",
    "consignment_note": "Consignment note",
    "receipt": "Receipt",
    "invoice": "Invoice",
    "manifest": "Manifest",
    "test_page": "Test page",
}
DEFAULT_TERMS = "Goods are carried subject to the carrier's conditions of carriage. Claims for loss or damage must be made within the period the carrier states."


def design_size(doc_type: str) -> tuple:
    return LABEL if doc_type in ("label", "master_label") else A4


# ---- the 4 x 6 label ---------------------------------------------------------------------------------------------
def draw_label(s: Sheet, d: dict) -> None:
    left, right = 4.0, s.w - 4.0
    width = right - left
    master = bool(d.get("master"))
    s.box(0.4, 0.4, s.w - 0.8, s.h - 0.8, 0.2)                      # hairline just inside the edge: a test print shows where the printer cuts off
    y = 4.0
    s.text(left, y, width * 0.68, 8, d["company"].upper(), 5.2, True)
    s.text(left + width * 0.68, y, width * 0.32, 8, d["branch"], 5.2, True, "right")
    y += 9
    s.rule(left, y, right)
    y += 1.5
    s.text(left, y, width * 0.66, 8, d["shipment_ref"], 4.4, True)
    s.text(left + width * 0.66, y, width * 0.34, 8, "MASTER" if master else f"P {d['package_no']} / {d['package_total']}", 5.2 if not master else 4.8, True, "right")
    y += 9.5
    used = s.bars(d["code"], left + 3, y, 17, width - 6)
    s.text(left, y + 17.5, width, 4.5, d["code"], 3.2, align="center")
    qr_top = y + 22.5
    qr = s.qr(d["code"], right - 26, qr_top - 1, 26)               # the code holds the reference only, never a name or a phone number
    s.text(left, qr_top, width - 27, 5, "TO:", 3.2, True)
    s.text(left, qr_top + 5.5, width - 27, 9, d["to_name"].upper(), 5.8, True)
    s.text(left, qr_top + 14.5, width - 27, 6, d["to_phone"], 4.0)
    y = qr_top + qr
    s.text(left, y, width, 11, d["to_place"], 6.4, True)
    y += 12
    s.rule(left, y, right)
    y += 1
    s.text(left, y, width, 5, "FROM: " + d["from_line"], 3.2)
    y += 6
    s.rule(left, y, right)
    y += 1
    s.text(left, y, width, 5.5, f"CARRIER: {d['carrier'] or '-'}    TRK: {d['tracking'] or '-'}", 3.5)
    s.text(left, y + 5.5, width, 5.5, f"WEIGHT: {d['weight']}   SIZE: {d['size']}", 3.5)
    s.text(left, y + 11, width * 0.7, 5.5, f"CONTENTS: {d['contents'] or '-'}", 3.5)
    if d.get("fragile"):
        s.box(left + width * 0.72, y + 11, width * 0.28, 5.5, 0.5)
        s.text(left + width * 0.72, y + 11, width * 0.28, 5.5, "FRAGILE", 3.5, True, "center")
    s.text(left, s.h - 9, width, 5, f"{d['date']}   {d['staff']}", 2.8)
    if d.get("stamp"):
        s.stamp(d["stamp"], right - 36, s.h - 13, 36, 6.5)


# ---- A4 pieces -------------------------------------------------------------------------------------------------------
def a4_head(s: Sheet, d: dict, title: str, ref: str, side: str = "") -> float:
    s.text(LEFT, 10, 110, 9, d["company"].upper(), 7, True)
    s.text(LEFT, 19.5, 110, 6, f"{title}    Branch: {d['branch']}", 3.8)
    if d.get("contact"):
        s.text(LEFT, 25.5, 100, 5, d["contact"], 2.9)
    s.text(120, 10, RIGHT - 120, 7, ref, 4.8, True, "right")
    if side:
        s.text(120, 17.5, RIGHT - 120, 6, side, 3.8, True, "right")
    if d.get("stamp"):
        s.stamp(d["stamp"], RIGHT - 40, 25, 40, 6.5)
    s.rule(LEFT, 33, RIGHT, 0.5)
    return 37.0


def a4_foot(s: Sheet, d: dict) -> None:
    s.rule(LEFT, 285, RIGHT)
    s.text(LEFT, 286, 140, 5, f"{d['date']}   Served by: {d['staff']}", 3.0)
    if d.get("footer"):
        s.text(LEFT, 281, 180, 4.5, d["footer"], 3.0, align="center")
    if d.get("page_of"):
        s.text(RIGHT - 30, 286, 30, 5, d["page_of"], 3.0, align="right")


def kv(s: Sheet, x, y, label, value, w=85, bold=False, size=3.7) -> None:
    s.text(x, y, 34, 5.8, label, size - 0.3)
    s.text(x + 34, y, w - 34, 5.8, value, size, bold)


def money_line(s: Sheet, x, y, label, amount, w=85, bold=False) -> None:
    s.text(x, y, w - 38, 6, label, 3.8, bold)
    s.text(x + w - 40, y, 40, 6, amount, 3.8, bold, "right")


# ---- consignment note (two copies) -------------------------------------------------------------------------------------
def draw_consignment_note(s: Sheet, d: dict) -> None:
    y = a4_head(s, d, "Consignment note", d["shipment_ref"], d["copy_name"])
    s.bars(d["code"], LEFT, y, 14, 100)
    s.text(LEFT, y + 14.5, 100, 4.5, d["code"], 3.0)
    s.qr(d["code"], RIGHT - 28, y - 3, 28)
    y += 28
    for x, title, lines in ((LEFT, "SENDER", d["sender_lines"]), (112, "RECIPIENT", d["recipient_lines"])):
        s.text(x, y, 83, 5, title, 3.3, True)
        for n, line in enumerate(lines[:4]):
            s.text(x, y + 5.5 + 5.2 * n, 83, 5.2, line, 3.9, bold=(n == 0))
    y += 29
    columns = [("PKG", 24, "left"), ("WEIGHT", 24, "right"), ("BILLED WT", 26, "right"), ("SIZE (cm)", 38, "left"), ("CONTENTS", 68, "left")]
    rows = d["packages"][:NOTE_PACKAGE_ROWS]
    y = s.table(LEFT, y, columns, rows)
    if len(d["packages"]) > NOTE_PACKAGE_ROWS:
        s.text(LEFT, y + 0.5, 150, 5, f"... and {len(d['packages']) - NOTE_PACKAGE_ROWS} more packages (see the manifest or labels)", 3.2)
        y += 6
    y += 3
    s.text(LEFT, y, 180, 6, f"CARRIER: {d['carrier'] or 'not booked yet'}    SERVICE: {d['service'] or '-'}    TRACKING: {d['tracking'] or '-'}", 3.8)
    y += 9
    s.text(LEFT, y, 80, 5.5, "CHARGES", 3.3, True)
    s.text(112, y, 80, 5.5, "PAYMENT", 3.3, True)
    base = y + 6
    for n, (label, amount) in enumerate(d["charges"][:7]):
        money_line(s, LEFT, base + 5.6 * n, label, amount)
    money_line(s, LEFT, base + 5.6 * min(len(d["charges"]), 7) + 1, "Total", d["total"], bold=True)
    money_line(s, 112, base, "Paid", d["paid"], 83)
    money_line(s, 112, base + 5.6, "Balance", d["balance"], 83, True)
    s.text(LEFT, 222, 180, 14, d["terms"], 3.0, wrap=True)
    for x, title in ((LEFT, "Sender's signature"), (112, "Staff signature")):
        s.rule(x, 255, x + 80)
        s.text(x, 256, 80, 5, title, 3.1)
    a4_foot(s, d)


# ---- receipt -----------------------------------------------------------------------------------------------------------
def draw_receipt(s: Sheet, d: dict) -> None:
    y = a4_head(s, d, "Receipt", d["receipt_no"], "PAYMENT RECEIVED")
    y += 6
    rows = [("Received from", d["customer"]), ("For shipment", d["shipment_ref"]), ("Recipient", d["recipient"]), ("Paid by", d["method"])]
    if d.get("reference"):
        rows.append(("Reference", d["reference"]))
    for label, value in rows:
        kv(s, LEFT, y, label, value, 180, size=4.0)
        y += 7
    y += 3
    s.box(LEFT, y, 180, 20, 0.5)
    s.text(LEFT + 4, y + 1, 90, 8, "AMOUNT RECEIVED", 3.6, True)
    s.text(LEFT + 4, y + 8, 172, 11, d["amount"], 8.5, True)
    y += 26
    if d.get("rate"):
        kv(s, LEFT, y, "Exchange rate used", d["rate"], 180, size=3.9)
        y += 6.5
        kv(s, LEFT, y, "Counted towards the bill", d["converted"], 180, size=3.9, bold=True)
        y += 6.5
    if d.get("change"):
        kv(s, LEFT, y, "Change given back", d["change"], 180, size=3.9, bold=True)
        y += 6.5
    y += 3
    s.rule(LEFT, y, RIGHT)
    y += 3
    kv(s, LEFT, y, "Shipment total", d["billed"], 180, size=3.9)
    kv(s, LEFT, y + 6.5, "Paid so far", d["paid"], 180, size=3.9)
    kv(s, LEFT, y + 13, "Balance still due", d["balance"], 180, size=4.2, bold=True)
    s.rule(LEFT, 150, LEFT + 80)
    s.text(LEFT, 151, 80, 5, "Received by (signature)", 3.1)
    a4_foot(s, d)


# ---- invoice ---------------------------------------------------------------------------------------------------------------
def draw_invoice(s: Sheet, d: dict) -> None:
    y = a4_head(s, d, "Invoice", d["invoice_no"], f"Issued {d['issued_on']}    for {d['shipment_ref'][-14:]}")
    if d.get("voided"):
        s.stamp("VOIDED", 112, 25, 40, 6.5)
        s.text(LEFT, 268, 180, 5, "THIS INVOICE WAS VOIDED: " + d["void_reason"], 3.4, True)
    s.text(LEFT, y, 83, 5, "BILL TO", 3.3, True)
    for n, line in enumerate(d["bill_to"][:3]):
        s.text(LEFT, y + 5.5 + 5.2 * n, 83, 5.2, line, 3.9, bold=(n == 0))
    s.text(112, y, 83, 5, "SHIPMENT", 3.3, True)
    for n, line in enumerate(d["route_lines"][:3]):
        s.text(112, y + 5.5 + 5.2 * n, 83, 5.2, line, 3.9)
    y += 28
    y = s.table(LEFT, y, [("DESCRIPTION", 120, "left"), ("AMOUNT", 60, "right")], d["lines"][:18], row_h=6.6, size=3.8)
    y += 4
    money_line(s, 105, y, "Total", d["total"], 90, True)
    money_line(s, 105, y + 6.5, "Paid to date", d["paid"], 90)
    money_line(s, 105, y + 13, "Balance on the day of printing", d["balance"], 90, True)
    if d["payments"]:
        s.text(LEFT, y, 85, 5.5, "PAYMENTS RECEIVED", 3.3, True)
        for n, line in enumerate(d["payments"][:8]):
            s.text(LEFT, y + 6 + 5.2 * n, 88, 5.2, line, 3.3)
    a4_foot(s, d)


# ---- manifest ---------------------------------------------------------------------------------------------------------------
def draw_manifest(s: Sheet, d: dict) -> None:
    y = a4_head(s, d, "Carrier manifest", d["manifest_no"], f"{d['carrier'].upper()}")
    s.qr(d["manifest_no"], RIGHT - 24, 33.5, 24)
    kv(s, LEFT, y, "Carrier", d["carrier"], 120, True, 4.0)
    kv(s, LEFT, y + 6.5, "Status", d["status"], 120, size=3.8)
    kv(s, LEFT, y + 13, "Shipments / parcels", f"{d['shipment_count']} / {d['package_count']}", 120, size=3.8)
    y += 24
    columns = [("SHIPMENT", 46, "left"), ("TRACKING", 36, "left"), ("TO", 54, "left"), ("PCS", 12, "right"), ("KG", 18, "right"), ("CHK", 14, "center")]
    y = s.table(LEFT, y, columns, d["rows"], row_h=6.6, size=3.3)
    if d.get("last"):
        y += 8
        s.text(LEFT, y, 180, 6, f"Total parcels: {d['package_count']}    Total weight: {d['total_weight']}", 4.0, True)
        y += 12
        s.text(LEFT, y, 180, 5.5, "HANDED OVER TO THE CARRIER", 3.4, True)
        names = d.get("handover") or {}
        s.text(LEFT, y + 7, 180, 6, f"Name: {names.get('name') or '______________________________'}    ID / vehicle: {names.get('ref') or '____________________'}", 3.8)
        s.text(LEFT, y + 14, 180, 6, f"Parcels counted: {names.get('count') or '________'}    Date and time: {names.get('when') or '____________________'}", 3.8)
        for x, title in ((LEFT, "Carrier's signature"), (112, "Staff signature")):
            s.rule(x, y + 32, x + 80)
            s.text(x, y + 33, 80, 5, title, 3.1)
    a4_foot(s, d)


def draw_test_page(s: Sheet, d: dict) -> None:
    """A ruler frame and a few barcodes, to see where the printer cuts off and whether bars come out clean."""
    s.box(0.4, 0.4, s.w - 0.8, s.h - 0.8, 0.3)
    s.text(5, 5, s.w - 10, 8, "Labuuh Cargo test page", 5, True)
    s.text(5, 14, s.w - 10, 6, f"Page {s.w:g} x {s.h:g} mm    {d['printer']}", 3.4)
    for n in range(0, int(s.w), 10):
        s.fill(n, 24, 0.2, 3 if n % 50 else 6)
    s.bars("LBC-TEST-0123456789", 8, 34, 16, s.w - 16)
    s.qr("LBC-TEST-0123456789", 8, 54, 30)
    s.text(5, s.h - 12, s.w - 10, 6, "If the frame is cut off on any side, choose another paper size for this printer.", 3.0)


DRAWERS = {"label": draw_label, "master_label": draw_label, "consignment_note": draw_consignment_note, "receipt": draw_receipt,
           "invoice": draw_invoice, "manifest": draw_manifest, "test_page": draw_test_page}
