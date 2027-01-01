"""Sample documents with made-up content, to try a printer or look at the layouts without any shipment (python -m printing.cli --sample ...)."""
from printing import documents

COMMON = {"company": "Labuuh Cargo", "branch": "Nairobi", "staff": "Sample Staff", "date": "01 Jan 2027 10:00"}


def _snap(doc_type, pages, ref):
    return {"doc_type": doc_type, "version": 1, "size": list(documents.design_size(doc_type)), "pages": pages, "title": f"Sample {doc_type}", "ref": ref, "entity_id": "sample"}


def label(count: int = 3, master: bool = False) -> dict:
    ref = "LBC-NBO-2027-000457"
    base = {**COMMON, "shipment_ref": ref, "to_name": "Amina Hassan", "to_phone": "+252 61 000 0000", "to_place": "Mogadishu, Somalia", "from_line": "Ali Mohamed 0700 111 222",
            "carrier": "DHL", "tracking": "1234567890", "contents": "Clothes"}
    if master:
        return _snap("master_label", [{**base, "code": ref, "master": True, "package_no": 0, "package_total": count, "weight": f"{12.5 * count:g} kg", "size": f"{count} package(s)", "fragile": True}], ref)
    return _snap("label", [{**base, "code": f"{ref}-P{n:02d}", "package_no": n, "package_total": count, "weight": "12.5 kg", "size": "40x30x25 cm", "fragile": n == 1} for n in range(1, count + 1)], ref)


def consignment_note() -> dict:
    common = {**COMMON, "shipment_ref": "LBC-NBO-2027-000457", "code": "LBC-NBO-2027-000457", "sender_lines": ["Ali Mohamed", "0700 111 222", "Eastleigh, Nairobi"],
              "recipient_lines": ["Amina Hassan", "+252 61 000 0000", "Hodan district", "Mogadishu, Somalia"], "carrier": "DHL", "service": "Express", "tracking": "1234567890",
              "packages": [[f"P{n:02d}", "12.5 kg", "15 kg", "40x30x25", "Clothes"] for n in range(1, 4)],
              "charges": [("Freight", "KES 18,500.00"), ("Packaging", "KES 500.00")], "total": "KES 19,000.00", "paid": "KES 19,000.00", "balance": "KES 0.00", "terms": documents.DEFAULT_TERMS}
    return _snap("consignment_note", [{**common, "copy_name": "CUSTOMER COPY"}, {**common, "copy_name": "OFFICE COPY"}], "LBC-NBO-2027-000457")


def receipt() -> dict:
    return _snap("receipt", [{**COMMON, "receipt_no": "RCT-NBO-2027-000123", "shipment_ref": "LBC-NBO-2027-000457", "customer": "Ali Mohamed", "recipient": "Amina Hassan", "method": "Cash",
                              "reference": "", "amount": "USD 150.00", "rate": "1 USD = 129.5 KES", "converted": "KES 19,425.00", "change": "KES 425.00", "billed": "KES 19,000.00",
                              "paid": "KES 19,000.00", "balance": "KES 0.00"}], "RCT-NBO-2027-000123")


def invoice() -> dict:
    return _snap("invoice", [{**COMMON, "invoice_no": "INV-NBO-2027-000031", "issued_on": "2027-01-01", "voided": False, "void_reason": "", "shipment_ref": "LBC-NBO-2027-000457", "bill_to": ["Ali Mohamed", "0700 111 222"], "route_lines": ["To: Amina Hassan", "Mogadishu, Somalia", "Carrier: DHL  Tracking: 1234567890"],
                              "lines": [["Freight", "KES 18,500.00"], ["Packaging", "KES 500.00"]], "total": "KES 19,000.00", "paid": "KES 10,000.00", "balance": "KES 9,000.00",
                              "payments": ["2027-01-01  KES 10,000.00  M-Pesa  RCT-NBO-2027-000122"]}], "LBC-NBO-2027-000457")


def manifest(shipments: int = 30) -> dict:
    rows = [[f"NBO-2027-{n:06d}", f"DHL-{1000 + n}", f"Recipient {n} (Somalia)", 2, "9.5", ""] for n in range(1, shipments + 1)]
    chunks = [rows[i:i + documents.ROWS_PER_MANIFEST_PAGE] for i in range(0, len(rows), documents.ROWS_PER_MANIFEST_PAGE)]
    pages = [{**COMMON, "manifest_no": "MAN-NBO-2027-000012", "carrier": "DHL", "status": "Sealed, ready to hand over", "shipment_count": shipments, "package_count": shipments * 2, "rows": c,
              "last": n == len(chunks) - 1, "total_weight": f"{shipments * 9.5:g} kg", "handover": None, "page_of": f"Page {n + 1} of {len(chunks)}"} for n, c in enumerate(chunks)]
    return _snap("manifest", pages, "MAN-NBO-2027-000012")


SAMPLES = {"label": label, "master": lambda: label(3, True), "note": consignment_note, "receipt": receipt, "invoice": invoice, "manifest": manifest}
