"""Printing as the app uses it: build a document, send it to a printer or a PDF, write it in the print history, reprint from the saved copy.

Rules:
* The first successful print of a document is an ORIGINAL. Every later one is a REPRINT: it needs a reason, is stamped REPRINT on the paper, and by default is drawn
  from the saved snapshot of the original, so it says exactly what the original said.
* A print that failed is written down as failed and does not count as the original; it can be retried from the history.
* Print history is shared with the other computers (an audit trail); the snapshot travels with it.
"""
import json
import uuid

from database.queries.permissions import require
from printing import render, snapshots
from printing.documents import DOC_TYPES
from sync import outbox

SETTING_KEYS = ("printer", "paper")
DEFAULT_LABEL_SIZE = (100.0, 150.0)


class NeedReason(ValueError):
    """The document was printed before, so a reprint reason is required."""


# ---- per-document-type printer settings (this computer only: printers differ per PC) ------------------------------------
def settings_for(db, doc_type: str) -> dict:
    group = "label" if doc_type in ("label", "master_label") else doc_type
    return {"printer": db.get_setting(f"print_{group}_printer") or "", "paper": db.get_setting(f"print_{group}_paper") or ""}


def save_settings(db, doc_group: str, printer: str, paper: str) -> None:
    db.set_setting(f"print_{doc_group}_printer", printer)
    db.set_setting(f"print_{doc_group}_paper", paper)


def label_size(db) -> tuple:
    text = db.get_setting("print_label_size") or ""
    try:
        w, h = (float(x) for x in text.lower().split("x"))
        if 30 <= w <= 300 and 30 <= h <= 400:
            return (w, h)
    except ValueError:
        pass
    return DEFAULT_LABEL_SIZE


# ---- history ----------------------------------------------------------------------------------------------------------
def history(db, doc_type: str = None, entity_id: str = None, limit: int = 200) -> list:
    where, args = [], []
    if doc_type:
        where.append("j.doc_type = ?")
        args.append(doc_type)
    if entity_id:
        where.append("j.entity_id = ?")
        args.append(entity_id)
    with db.get_db() as conn:
        rows = conn.execute("SELECT j.id, j.doc_type, j.entity_id, j.entity_ref, j.kind, j.reason, j.copies, j.destination, j.printer_name, j.status, j.error, j.created_at, u.name AS who "
                            f"FROM print_jobs j LEFT JOIN users u ON u.id = j.printed_by {'WHERE ' + ' AND '.join(where) if where else ''} ORDER BY j.created_at DESC, j.rowid DESC LIMIT ?",
                            (*args, limit)).fetchall()
    return [dict(r, title=DOC_TYPES.get(r["doc_type"], r["doc_type"])) for r in rows]


def last_original(db, doc_type: str, entity_id: str):
    """The job whose snapshot a reprint is drawn from: the earliest SUCCESSFUL original."""
    with db.get_db() as conn:
        row = conn.execute("SELECT * FROM print_jobs WHERE doc_type = ? AND entity_id = ? AND status = 'sent' ORDER BY created_at, rowid LIMIT 1", (doc_type, entity_id)).fetchone()
    return dict(row) if row else None


def printed_before(db, doc_type: str, entity_id: str) -> int:
    with db.get_db() as conn:
        return conn.execute("SELECT count(*) FROM print_jobs WHERE doc_type = ? AND entity_id = ? AND status = 'sent'", (doc_type, entity_id)).fetchone()[0]


def snapshot_of(db, job_id: str) -> dict:
    with db.get_db() as conn:
        row = conn.execute("SELECT snapshot FROM print_jobs WHERE id = ?", (job_id,)).fetchone()
    if not row:
        raise ValueError("Unknown print job.")
    return json.loads(row["snapshot"])


# ---- building -------------------------------------------------------------------------------------------------------------
def build(db, staff_name: str, doc_type: str, entity_id: str, package_ids: list = None) -> dict:
    if doc_type == "label":
        return snapshots.labels(db, staff_name, entity_id, package_ids)
    if doc_type == "master_label":
        return snapshots.labels(db, staff_name, entity_id, master=True)
    builder = {"consignment_note": snapshots.consignment_note, "invoice": snapshots.invoice, "receipt": snapshots.receipt, "manifest": snapshots.manifest}[doc_type]
    return builder(db, staff_name, entity_id)


# ---- printing ---------------------------------------------------------------------------------------------------------------
def _record(db, user_id: str, snapshot: dict, *, kind: str, reason: str, copies: int, destination: str, printer_name: str, status: str, error: str) -> str:
    job_id = str(uuid.uuid4())
    data = {"doc_type": snapshot["doc_type"], "entity_id": snapshot["entity_id"], "entity_ref": snapshot.get("ref", ""), "kind": kind, "reason": reason, "copies": copies,
            "destination": destination, "printer_name": printer_name, "status": status, "error": error, "snapshot": json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"))}
    with db.get_db(write=True) as conn:
        conn.execute("INSERT INTO print_jobs (id, tenant_id, branch_id, doc_type, entity_id, entity_ref, kind, reason, copies, destination, printer_name, status, error, snapshot, printed_by, created_at) "
                     "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (job_id, db.get_setting("tenant_id"), db.get_setting("branch_id"), data["doc_type"], data["entity_id"], data["entity_ref"], kind, reason, copies, destination,
                      printer_name, status, error, data["snapshot"], user_id, outbox.now_iso()))
        outbox.queue(conn, "print.record", "print_jobs", job_id, data, user_id)
    return job_id


def print_document(db, user: dict, doc_type: str, entity_id: str, *, printer: str = "", paper: str = "", pdf_path: str = "", copies: int = 1, reason: str = "",
                   use_saved_copy: bool = True, package_ids: list = None, snapshot: dict = None) -> dict:
    """Print (or write a PDF of) a document. Returns {'job_id', 'status', 'kind', 'pages', 'error'}.
    A document printed before is a reprint: `reason` is required, and the saved copy of the original is used unless `use_saved_copy` is False."""
    if doc_type not in DOC_TYPES or doc_type == "test_page":
        raise ValueError("Unknown document.")
    if not printer and not pdf_path:
        raise ValueError("Choose a printer, or save as a PDF file.")
    if not 1 <= copies <= 50:
        raise ValueError("Copies must be between 1 and 50.")
    with db.get_db() as conn:
        require(conn, user["id"], "print.record")
    earlier = printed_before(db, doc_type, entity_id)
    kind = "reprint" if earlier else "original"
    reason = reason.strip()
    if kind == "reprint" and not reason:
        raise NeedReason("This was printed before. Say why it is being printed again.")
    if snapshot is None:
        # an invoice is rebuilt each time: its lines are frozen in the invoice itself, and a reprint must show whether it has been VOIDED since
        original = last_original(db, doc_type, entity_id) if (kind == "reprint" and use_saved_copy and doc_type != "invoice") else None
        snapshot = json.loads(original["snapshot"]) if original else build(db, user["name"], doc_type, entity_id, package_ids)
        if original and package_ids and doc_type == "label":          # a single label of a set that was printed before: take just those pages from the saved copy
            wanted = {p["code"] for p in build(db, user["name"], "label", entity_id, package_ids)["pages"]}
            snapshot = {**snapshot, "pages": [p for p in snapshot["pages"] if p["code"] in wanted] or snapshot["pages"]}
    stamp = f"REPRINT {earlier}" if kind == "reprint" else ""
    page_mm = label_size(db) if doc_type in ("label", "master_label") else None
    status, error, pages = "sent", "", 0
    try:
        if pdf_path:
            pages = render.to_pdf(pdf_path, snapshot, stamp, copies)["pages"]
        else:
            pages = render.to_printer(printer, snapshot, paper, stamp, copies, page_mm)["pages"]
    except render.PrintError as problem:
        status, error = "failed", str(problem)
    except Exception as problem:  # noqa: BLE001 - a driver can fail in many ways; staff get a message and a Retry
        status, error = "failed", f"The print did not complete: {problem}"
    job_id = _record(db, user["id"], snapshot, kind=kind, reason=reason, copies=copies, destination="pdf" if pdf_path else "printer",
                     printer_name="" if pdf_path else printer, status=status, error=error)
    return {"job_id": job_id, "status": status, "kind": kind, "pages": pages, "error": error}


def retry(db, user: dict, job_id: str, *, printer: str = "", paper: str = "", pdf_path: str = "") -> dict:
    """Send a failed job again with the same content. If it works it counts as the print (original or reprint) it was meant to be."""
    with db.get_db() as conn:
        job = conn.execute("SELECT * FROM print_jobs WHERE id = ?", (job_id,)).fetchone()
    if not job or job["status"] != "failed":
        raise ValueError("Only a failed print can be retried.")
    if not printer and not pdf_path:
        printer = job["printer_name"]
    if not printer and not pdf_path:
        raise ValueError("Choose a printer, or save as a PDF file.")
    snapshot = json.loads(job["snapshot"])
    if job["kind"] == "reprint":
        return print_document(db, user, job["doc_type"], job["entity_id"], printer=printer, paper=paper, pdf_path=pdf_path, copies=job["copies"], reason=job["reason"], snapshot=snapshot)
    return print_document(db, user, job["doc_type"], job["entity_id"], printer=printer, paper=paper, pdf_path=pdf_path, copies=job["copies"], snapshot=snapshot)


def reprint_from_history(db, user: dict, job_id: str, reason: str, *, printer: str = "", paper: str = "", pdf_path: str = "", copies: int = None) -> dict:
    with db.get_db() as conn:
        job = conn.execute("SELECT * FROM print_jobs WHERE id = ?", (job_id,)).fetchone()
    if not job:
        raise ValueError("Unknown print job.")
    return print_document(db, user, job["doc_type"], job["entity_id"], printer=printer or job["printer_name"], paper=paper, pdf_path=pdf_path, copies=copies or job["copies"], reason=reason,
                          snapshot=json.loads(job["snapshot"]))


def print_test_page(db, user: dict, *, printer: str = "", paper: str = "", pdf_path: str = "", page_mm: tuple = None) -> dict:
    """A frame and sample codes to check the printer and paper size. Not written to the history."""
    snapshot = snapshots.test_page(db, user["name"], printer, page_mm or label_size(db))
    if pdf_path:
        return {"status": "sent", "pages": render.to_pdf(pdf_path, snapshot)["pages"], "error": ""}
    try:
        return {"status": "sent", "pages": render.to_printer(printer, snapshot, paper, page_mm=page_mm)["pages"], "error": ""}
    except render.PrintError as problem:
        return {"status": "failed", "pages": 0, "error": str(problem)}
