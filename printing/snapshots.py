"""Builds the content of a document from the database, as plain text and numbers. That dictionary is what is saved with the print (the "snapshot"),
so a reprint is drawn from exactly the same content even if the shipment was edited afterwards. Nothing in here draws anything."""
from datetime import datetime, timedelta, timezone

from database.queries import branding, invoices, manifests, reference, shipments
from database.queries.money import format_money
from printing import documents


def _now() -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=3)).strftime("%d %b %Y %H:%M")      # East Africa time


def _kg(grams) -> str:
    return f"{(grams or 0) / 1000:g} kg"


def _size(p: dict) -> str:
    return f"{p['length_mm'] / 10:g}x{p['width_mm'] / 10:g}x{p['height_mm'] / 10:g} cm" if p["length_mm"] or p["width_mm"] or p["height_mm"] else "-"


def _common(db, staff_name: str) -> dict:
    b = branding.get(db)
    return {"company": b["company_name"], "branch": b["branch_name"], "staff": staff_name, "date": _now(),
            "contact": "   ".join(x for x in (b["address"], b["phone"], b["email"]) if x), "footer": b["footer_text"]}


def _snapshot(doc_type: str, pages: list, title: str, ref: str, entity_id: str, size=None) -> dict:
    return {"doc_type": doc_type, "version": 1, "size": list(size or documents.design_size(doc_type)), "pages": pages, "title": title, "ref": ref, "entity_id": entity_id}


def _person(snapshot_json: dict) -> list:
    lines = [snapshot_json.get("name", ""), snapshot_json.get("phone", ""), snapshot_json.get("address", "") or snapshot_json.get("residence", "")]
    place = ", ".join(x for x in (snapshot_json.get("city", ""), snapshot_json.get("country", "")) if x)
    return [x for x in [*lines, place] if x]


# ---- labels -------------------------------------------------------------------------------------------------------
def labels(db, staff_name: str, shipment_id: str, package_ids: list = None, master: bool = False) -> dict:
    """One label per package (or only the chosen ones), or the single master label of the whole shipment."""
    s = shipments.get_shipment(db, shipment_id)
    r, snd = s["recipient"], s["sender"]
    base = {**_common(db, staff_name), "shipment_ref": s["ref"], "to_name": r.get("name", ""), "to_phone": r.get("phone", ""),
            "to_place": ", ".join(x for x in (r.get("city", ""), r.get("country", "")) if x) or s["destination_country"],
            "from_line": f"{snd.get('name', '')} {snd.get('phone', '')}".strip(), "carrier": s["carrier"], "tracking": s["tracking_no"], "contents": s["contents_category"]}
    live = [p for p in s["packages"] if not p["voided_at"]]
    if master:
        page = {**base, "code": s["ref"], "master": True, "package_no": 0, "package_total": len(live), "weight": _kg(sum(p["weight_g"] for p in live)),
                "size": f"{len(live)} package(s)", "fragile": any(p["fragile"] for p in live)}
        return _snapshot("master_label", [page], f"Master label {s['ref']}", s["ref"], shipment_id)
    chosen = [p for p in live if not package_ids or p["id"] in package_ids]
    if not chosen:
        raise ValueError("This shipment has no packages to label.")
    pages = [{**base, "code": p["package_ref"], "package_no": p["package_no"], "package_total": len(live), "weight": _kg(p["weight_g"]), "size": _size(p),
              "contents": p["description"] or s["contents_category"], "fragile": bool(p["fragile"])} for p in chosen]
    return _snapshot("label", pages, f"Labels {s['ref']}", s["ref"], shipment_id)


# ---- consignment note and invoice --------------------------------------------------------------------------------------
def _charge_lines(s: dict) -> list:
    return [(f"{c['kind'].title()} {c['description']}".strip(), format_money(c["amount_minor"], c["currency"])) for c in s["charges"]]


def consignment_note(db, staff_name: str, shipment_id: str) -> dict:
    s, t = shipments.get_shipment(db, shipment_id), None
    t = s["totals"]
    common = {**_common(db, staff_name), "shipment_ref": s["ref"], "code": s["ref"], "sender_lines": _person(s["sender"]), "recipient_lines": _person(s["recipient"]),
              "carrier": s["carrier"], "service": s["carrier_service"], "tracking": s["tracking_no"],
              "packages": [[p["package_ref"][-6:], _kg(p["weight_g"]), _kg(p["chargeable_weight_g"]), _size(p).replace(" cm", ""), p["description"] + (" (fragile)" if p["fragile"] else "")]
                           for p in s["packages"] if not p["voided_at"]],
              "charges": _charge_lines(s), "total": format_money(t["billed_minor"], t["currency"]), "paid": format_money(t["paid_minor"], t["currency"]),
              "balance": format_money(t["balance_minor"], t["currency"]), "terms": db.get_setting("print_terms") or documents.DEFAULT_TERMS}
    pages = [{**common, "copy_name": name} for name in ("CUSTOMER COPY", "OFFICE COPY")]
    return _snapshot("consignment_note", pages, f"Consignment note {s['ref']}", s["ref"], shipment_id)


def invoice(db, staff_name: str, invoice_id: str) -> dict:
    """The invoice as it was issued: its own number and charges. Paid and balance are as at the moment of printing. A voided invoice prints with VOIDED on it."""
    inv = invoices.get(db, invoice_id)
    s = shipments.get_shipment(db, inv["shipment_id"])
    t = s["totals"]
    payments = [f"{p['created_at'][:10]}  {'REVERSED ' if p['entry_type'] == 'reversal' else ''}{format_money(p['amount_minor'], p['currency'])}  {reference.payment_label(db, p['method'])}  {p['receipt_no'] or ''}"
                for p in s["payments"]]
    r = s["recipient"]
    page = {**_common(db, staff_name), "invoice_no": inv["invoice_no"], "issued_on": inv["issued_at"][:10], "shipment_ref": s["ref"],
            "bill_to": [inv["bill_to"].get("name", ""), inv["bill_to"].get("phone", "")],
            "route_lines": [f"To: {r.get('name', '')}", ", ".join(x for x in (r.get("city", ""), r.get("country", "")) if x), f"Carrier: {s['carrier'] or '-'}  Tracking: {s['tracking_no'] or '-'}"],
            "lines": [[desc, format_money(amount, inv["currency"])] for desc, amount in inv["lines"]], "total": format_money(inv["total_minor"], inv["currency"]),
            "paid": format_money(t["paid_minor"], t["currency"]), "balance": format_money(t["balance_minor"], t["currency"]), "payments": payments,
            "voided": inv["status"] == "voided", "void_reason": inv["void_reason"]}
    return _snapshot("invoice", [page], f"Invoice {inv['invoice_no']}", inv["invoice_no"], invoice_id)


# ---- receipt ------------------------------------------------------------------------------------------------------------
def receipt(db, staff_name: str, payment_id: str) -> dict:
    with db.get_db() as conn:
        p = conn.execute("SELECT * FROM payments WHERE id = ?", (payment_id,)).fetchone()
        if not p:
            raise ValueError("Unknown payment.")
        if p["entry_type"] != "payment":
            raise ValueError("A receipt is printed for a payment, not for a reversal.")
        change = conn.execute("SELECT to_amount_minor, to_currency FROM cash_exchanges WHERE payment_id = ? AND kind = 'change_given'", (payment_id,)).fetchone()
    s = shipments.get_shipment(db, p["shipment_id"])
    t = s["totals"]
    shipment_ccy = s["currency"]
    rate = p["rate_to_shipment_ccy"] if p["rate_to_shipment_ccy"] not in (None, "1") else ""
    page = {**_common(db, staff_name), "receipt_no": p["receipt_no"] or "(no number)", "shipment_ref": s["ref"], "customer": s["customer_name"] or s["sender"].get("name", ""),
            "recipient": s["recipient"].get("name", ""), "method": reference.payment_label(db, p["method"]), "reference": p["reference"],
            "amount": format_money(p["amount_minor"], p["currency"]), "rate": f"1 {p['currency']} = {rate} {shipment_ccy}" if rate else "",
            "converted": format_money(p["amount_in_shipment_ccy_minor"], shipment_ccy) if rate else "",
            "change": format_money(change["to_amount_minor"], change["to_currency"]) if change else "",
            "billed": format_money(t["billed_minor"], shipment_ccy), "paid": format_money(t["paid_minor"], shipment_ccy), "balance": format_money(t["balance_minor"], shipment_ccy)}
    return _snapshot("receipt", [page], f"Receipt {page['receipt_no']}", page["receipt_no"], payment_id)


# ---- manifest ---------------------------------------------------------------------------------------------------------------
def manifest(db, staff_name: str, manifest_id: str) -> dict:
    m = manifests.get_manifest(db, manifest_id)
    rows = [[x["ref"][-18:], x["tracking_no"], f"{x['recipient'] or ''} ({x['destination_country']})", x["packages"], f"{(x['weight_g'] or 0) / 1000:g}", ""] for x in m["shipments"]]
    status = {"draft": "DRAFT (not sealed)", "sealed": "Sealed, ready to hand over", "dispatched": "Handed over", "cancelled": "Cancelled"}[m["status"]]
    h = m["handover"]
    handover = {"name": h["to_name"], "ref": h["to_ref"], "count": str(h["package_count"]), "when": (h["handed_at"] or "")[:16].replace("T", " ") + " UTC"} if h else None
    total_weight = _kg(sum(x["weight_g"] or 0 for x in m["shipments"]))
    chunks = [rows[i:i + documents.ROWS_PER_MANIFEST_PAGE] for i in range(0, max(len(rows), 1), documents.ROWS_PER_MANIFEST_PAGE)] or [[]]
    pages = [{**_common(db, staff_name), "manifest_no": m["manifest_no"], "carrier": m["carrier"], "status": status, "shipment_count": len(m["shipments"]), "package_count": m["packages"],
              "rows": chunk, "last": n == len(chunks) - 1, "total_weight": total_weight, "handover": handover, "page_of": f"Page {n + 1} of {len(chunks)}"} for n, chunk in enumerate(chunks)]
    return _snapshot("manifest", pages, f"Manifest {m['manifest_no']}", m["manifest_no"], manifest_id)


def test_page(db, staff_name: str, printer: str, size: tuple) -> dict:
    return _snapshot("test_page", [{**_common(db, staff_name), "printer": printer or "PDF file"}], "Test page", "test", "test", size=size)
