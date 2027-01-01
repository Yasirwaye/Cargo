"""Attachments: a photo or screenshot (for example the delivery), a scanned document, a PDF. Photos are shrunk on this computer to at most 350 KB and saved as JPEG, so a
year of them still fits the free database; the file is kept encrypted with everything else and sent to the server by its own call."""
import hashlib
import re
import uuid
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QImage

from database.queries.permissions import require
from sync import outbox
from sync.engine import RULES

MAX_BYTES = 350_000                         # the server accepts up to RULES["attachment_max_bytes"] (400,000)
MAX_SIDE = 1600
KINDS = {"delivery_photo": "Delivery photo", "document": "Document", "other": "Other"}
IMAGE_TYPES = (".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp", ".tif", ".tiff")


def _safe_name(name: str) -> str:
    cleaned = re.sub(r"[^\w .()-]", "_", Path(name).name).strip()[:80]
    return cleaned or "file"


def prepare(path) -> dict:
    """Read a file from disk and make it fit: {'filename', 'mime', 'data', 'sha256'}. Raises ValueError with a message for staff if it cannot be used."""
    path = Path(path)
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise ValueError(f"The file could not be read: {error.strerror or error}") from None
    if not raw:
        raise ValueError("That file is empty.")
    if raw[:4] == b"%PDF":
        if len(raw) > MAX_BYTES:
            raise ValueError(f"That PDF is {len(raw) // 1000} KB; the limit is {MAX_BYTES // 1000} KB. Use a smaller scan, or a photo of the page.")
        return {"filename": _safe_name(path.name if path.suffix.lower() == ".pdf" else path.stem + ".pdf"), "mime": "application/pdf", "data": raw, "sha256": hashlib.sha256(raw).hexdigest()}
    image = QImage()
    if not image.loadFromData(raw):
        raise ValueError("That file is not a photo, a screenshot or a PDF that this program can read.")
    if max(image.width(), image.height()) > MAX_SIDE:
        image = image.scaled(MAX_SIDE, MAX_SIDE, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    if image.hasAlphaChannel():                                      # a screenshot with transparency: put it on white, JPEG has no transparency
        flat = QImage(image.size(), QImage.Format.Format_RGB32)
        flat.fill(0xFFFFFFFF)
        from PySide6.QtGui import QPainter
        painter = QPainter(flat)
        painter.drawImage(0, 0, image)
        painter.end()
        image = flat
    data = b""
    for quality in (78, 68, 58, 48, 38):
        for scale in (1.0, 0.8, 0.65, 0.5):
            candidate = image if scale == 1.0 else image.scaled(int(image.width() * scale), int(image.height() * scale), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            storage = QByteArray()                                   # must stay referenced while the buffer uses it (a temporary here crashes Qt)
            buffer = QBuffer(storage)
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            candidate.convertToFormat(QImage.Format.Format_RGB32).save(buffer, "JPEG", quality)
            buffer.close()
            data = bytes(storage)
            if len(data) <= MAX_BYTES:
                return {"filename": _safe_name(path.stem + ".jpg"), "mime": "image/jpeg", "data": data, "sha256": hashlib.sha256(data).hexdigest()}
    raise ValueError("That picture could not be made small enough. Try a smaller one.")


def add(db, actor_id: str, shipment_id: str, path, kind: str = "document", note: str = "") -> str:
    """Attach a file to a shipment. Saved here now; sent to the server with the next sync (the bytes first, then the record)."""
    if kind not in KINDS:
        raise ValueError("Choose what kind of file this is.")
    prepared = path if isinstance(path, dict) else prepare(path)
    attachment_id, stamp = str(uuid.uuid4()), outbox.now_iso()
    with db.get_db(write=True) as conn:
        require(conn, actor_id, "attachment.add")
        if not conn.execute("SELECT 1 FROM shipments WHERE id = ?", (shipment_id,)).fetchone():
            raise ValueError("Unknown shipment.")
        if conn.execute("SELECT count(*) FROM attachments WHERE shipment_id = ?", (shipment_id,)).fetchone()[0] >= RULES["attachments_per_shipment"]:
            raise ValueError(f"A shipment can hold at most {RULES['attachments_per_shipment']} attachments.")
        tenant, branch = db.get_setting("tenant_id"), db.get_setting("branch_id")
        conn.execute("INSERT INTO attachment_files (id, tenant_id, branch_id, data, mime, sha256, uploaded) VALUES (?,?,?,?,?,?,0)", (attachment_id, tenant, branch, prepared["data"], prepared["mime"], prepared["sha256"]))
        conn.execute("INSERT INTO attachments (id, tenant_id, branch_id, shipment_id, kind, filename, mime, size_bytes, sha256, note, created_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                     (attachment_id, tenant, branch, shipment_id, kind, prepared["filename"], prepared["mime"], len(prepared["data"]), prepared["sha256"], note.strip(), actor_id, stamp))
        outbox.queue(conn, "attachment.add", "attachments", attachment_id, {"shipment_id": shipment_id, "kind": kind, "filename": prepared["filename"], "mime": prepared["mime"],
                                                                           "size_bytes": len(prepared["data"]), "sha256": prepared["sha256"], "note": note.strip()}, actor_id)
    return attachment_id


def for_shipment(db, shipment_id: str) -> list:
    with db.get_db() as conn:
        return [dict(r) for r in conn.execute("SELECT a.*, u.name AS who, (SELECT 1 FROM attachment_files f WHERE f.id = a.id) AS here FROM attachments a LEFT JOIN users u ON u.id = a.created_by "
                                              "WHERE a.shipment_id = ? ORDER BY a.created_at", (shipment_id,))]


def data_of(db, api, attachment_id: str) -> tuple:
    """(mime, bytes). Uses the copy on this computer; if it has not arrived yet it is fetched from the server (needs the internet) and kept."""
    with db.get_db() as conn:
        row = conn.execute("SELECT mime, data FROM attachment_files WHERE id = ?", (attachment_id,)).fetchone()
    if row:
        return row["mime"], bytes(row["data"])
    import base64
    answer = api.request("GET", f"/api/v1/files?id={attachment_id}")
    data = base64.b64decode(answer["data_b64"])
    if hashlib.sha256(data).hexdigest() != answer["sha256"]:
        raise ValueError("The file was damaged on the way. Try again.")
    with db.get_db(write=True) as conn:
        conn.execute("INSERT OR IGNORE INTO attachment_files (id, tenant_id, branch_id, data, mime, sha256, uploaded) VALUES (?,?,?,?,?,?,1)",
                     (attachment_id, db.get_setting("tenant_id"), db.get_setting("branch_id"), data, answer["mime"], answer["sha256"]))
    return answer["mime"], data
