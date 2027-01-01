"""Attachments: photos and documents on shipments, shrunk on the computer, sent to the server by their own calls, fetched by the other computers, shown on the phone, exported."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import base64
import hashlib
import json
import random
import tempfile
import unittest
import urllib.request
from pathlib import Path

from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from database.queries import attachments, operations, shipments
from database.queries.permissions import NotAllowed
from licensing.export import export_all
from sync import reseed
from sync.http import Refused
from tests import test_phase2b as p2
from tests.cloud_fixture import URL, admin_call
from tests.test_owner_licence_viewer import get
from tests.test_phase2b import COUNTER, MANAGER, WAREHOUSE, YEAR

app = QApplication.instance() or QApplication([])


def noisy_photo(path: Path, width=2400, height=1600, fmt="PNG") -> Path:
    """A big picture that cannot be compressed much (random pixels), like a detailed phone photo."""
    noise = os.urandom(width * height * 3)
    QImage(noise, width, height, width * 3, QImage.Format.Format_RGB888).copy().save(str(path), fmt)
    return path


class PrepareTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())

    def test_a_big_photo_becomes_a_small_jpeg_and_bad_files_are_refused_with_a_reason(self):
        big = noisy_photo(self.folder / "IMG_0001.png")
        self.assertGreater(big.stat().st_size, 1_000_000)
        prepared = attachments.prepare(big)
        self.assertEqual((prepared["mime"], prepared["filename"]), ("image/jpeg", "IMG_0001.jpg"))
        self.assertLessEqual(len(prepared["data"]), attachments.MAX_BYTES)
        image = QImage()
        self.assertTrue(image.loadFromData(prepared["data"]))
        self.assertLessEqual(max(image.width(), image.height()), attachments.MAX_SIDE)
        self.assertEqual(prepared["sha256"], hashlib.sha256(prepared["data"]).hexdigest())
        small_pdf = self.folder / "scan.pdf"
        small_pdf.write_bytes(b"%PDF-1.4\n" + b"x" * 5000)
        self.assertEqual(attachments.prepare(small_pdf)["mime"], "application/pdf")
        big_pdf = self.folder / "huge.pdf"
        big_pdf.write_bytes(b"%PDF-1.4\n" + b"x" * 400_000)
        with self.assertRaisesRegex(ValueError, "limit is 350 KB"):
            attachments.prepare(big_pdf)
        junk = self.folder / "notes.txt"
        junk.write_text("not a picture")
        with self.assertRaisesRegex(ValueError, "not a photo"):
            attachments.prepare(junk)
        empty = self.folder / "empty.jpg"
        empty.write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "empty"):
            attachments.prepare(empty)
        with self.assertRaisesRegex(ValueError, "could not be read"):
            attachments.prepare(self.folder / "missing.jpg")
        self.assertEqual(attachments._safe_name("../../etc/pass<>wd.jpg"), "pass__wd.jpg")

    def test_a_screenshot_with_transparency_is_flattened_onto_white(self):
        image = QImage(400, 300, QImage.Format.Format_ARGB32)
        image.fill(0)
        path = self.folder / "shot.png"
        image.save(str(path), "PNG")
        prepared = attachments.prepare(path)
        out = QImage()
        out.loadFromData(prepared["data"])
        self.assertGreater(QColor(out.pixel(5, 5)).red(), 240)


class AttachmentSyncTests(p2.Base):
    def ready_shipment(self, pc):
        return self.shipment(pc, carrier=p2.unique())

    def test_a_photo_travels_to_the_server_and_to_the_other_computer_and_comes_out_identical(self):
        a, b = self.ready(), self.ready()
        sid = self.ready_shipment(a)
        path = noisy_photo(Path(tempfile.mkdtemp()) / "delivery.png", 1000, 700)
        attachment = attachments.add(a.db, WAREHOUSE, sid, path, "delivery_photo", "left with the neighbour")
        self.assertEqual(attachments.for_shipment(a.db, sid)[0]["here"], 1)
        a.sync(); b.sync(); a.sync()
        self.assertEqual(self.server(f"SELECT kind, mime, size_bytes, note FROM attachments WHERE id = '{attachment}'")[0]["kind"], "delivery_photo")
        self.assertEqual(self.server(f"SELECT length(data) AS n FROM attachment_files WHERE id = '{attachment}'")[0]["n"], attachments.for_shipment(a.db, sid)[0]["size_bytes"])
        self.assertEqual(a.rows("SELECT uploaded FROM attachment_files")[0]["uploaded"], 1)
        mine = attachments.data_of(a.db, a.api, attachment)
        theirs = attachments.data_of(b.db, b.api, attachment)                   # B already fetched it during its sync (and would fetch it now if not)
        self.assertEqual(mine, theirs)
        self.assertEqual(b.rows("SELECT uploaded FROM attachment_files WHERE id = ?", (attachment,))[0]["uploaded"], 1)
        self.assertEqual(a.digest(), b.digest())
        trail = [s["what"] for s in operations.custody(b.db, sid)["shipment"]]
        self.assertIn("PHOTO", trail)

    def test_the_server_only_accepts_real_photos_and_pdfs_of_a_sensible_size_and_checks_every_detail(self):
        a = self.ready()
        sid = self.ready_shipment(a)
        a.sync()
        def upload(body):
            try:
                return a.api.request("POST", "/api/v1/files", body)
            except Refused as error:
                return error.status
        good = b"\xff\xd8\xff\xe0" + b"jpegdata" * 100
        self.assertEqual(upload({"id": "11111111-1111-4111-8111-111111111111", "data_b64": base64.b64encode(b"just text, not a picture").decode()}), 400)
        self.assertEqual(upload({"id": "11111111-1111-4111-8111-111111111112", "data_b64": base64.b64encode(good).decode(), "sha256": "0" * 64}), 400, "damaged on the way")
        self.assertEqual(upload({"id": "11111111-1111-4111-8111-111111111113", "data_b64": base64.b64encode(b"\xff\xd8\xff" + b"x" * 420_000).decode()}), 413)
        self.assertEqual(upload({"id": "not-an-id", "data_b64": "AAAA"}), 400)
        self.assertEqual(upload({"id": "11111111-1111-4111-8111-111111111114", "data_b64": "***"}), 400)
        self.assertEqual(upload({"id": "11111111-1111-4111-8111-111111111115", "data_b64": base64.b64encode(good).decode()})["ok"], True)
        self.assertTrue(upload({"id": "11111111-1111-4111-8111-111111111115", "data_b64": base64.b64encode(good).decode()})["already"], "sending the same file twice is harmless")
        # a record that does not match its file, or has no file, or names a shipment that is not ours, is refused
        meta = {"shipment_id": sid, "kind": "document", "filename": "a.jpg", "mime": "image/jpeg", "size_bytes": len(good), "sha256": hashlib.sha256(good).hexdigest(), "note": ""}
        cases = [("11111111-1111-4111-8111-111111111115", {**meta, "sha256": "f" * 64}), ("11111111-1111-4111-8111-111111111115", {**meta, "size_bytes": 5}),
                 ("11111111-1111-4111-8111-111111111116", meta),                                        # no file was sent for this id
                 ("11111111-1111-4111-8111-111111111115", {**meta, "kind": "selfie"}), ("11111111-1111-4111-8111-111111111115", {**meta, "filename": "///"}),
                 ("11111111-1111-4111-8111-111111111115", {**meta, "shipment_id": "22222222-2222-4222-8222-222222222222"})]
        for file_id, data in cases:
            a.raw_mutation("attachment.add", "attachments", file_id, data, user=WAREHOUSE)
        self.assertEqual(len(a.sync().rejected), len(cases))
        self.assertEqual(self.server(f"SELECT count(*) AS n FROM attachments WHERE shipment_id = '{sid}'")[0]["n"], 0)
        a.raw_mutation("attachment.add", "attachments", "11111111-1111-4111-8111-111111111115", meta, user=WAREHOUSE)
        self.assertEqual(len(a.sync().rejected), 0)
        a.raw_mutation("attachment.add", "attachments", "11111111-1111-4111-8111-111111111115", meta, user="u-acc")             # an accountant may not attach
        self.assertEqual(len(a.sync().rejected), 1)

    def test_at_most_ten_per_shipment_and_only_staff_who_handle_parcels(self):
        a = self.ready()
        sid = self.ready_shipment(a)
        path = self.tiny_jpeg()
        for n in range(10):
            attachments.add(a.db, COUNTER, sid, path, "other", f"n{n}")
        with self.assertRaises(ValueError):
            attachments.add(a.db, COUNTER, sid, path, "other", "one too many")
        with self.assertRaises(NotAllowed):
            attachments.add(a.db, "u-acc", self.ready_shipment(a), path, "other")
        with self.assertRaises(ValueError):
            attachments.add(a.db, COUNTER, sid, path, "selfie")
        a.sync()
        self.assertEqual(self.server(f"SELECT count(*) AS n FROM attachments WHERE shipment_id = '{sid}'")[0]["n"], 10)

    def tiny_jpeg(self) -> Path:
        path = Path(tempfile.mkdtemp()) / "small.png"
        image = QImage(60, 40, QImage.Format.Format_RGB32)
        image.fill(QColor("red"))
        image.save(str(path), "PNG")
        return path

    def test_a_delivery_can_carry_a_photo_and_a_bad_photo_stops_the_delivery_being_half_recorded(self):
        from ui.dialogs.operations_dialogs import DeliveryDialog
        from database.queries import manifests
        a = self.ready()
        carrier = p2.unique()
        sid = self.shipment(a, carrier=carrier)
        man = manifests.create(a.db, WAREHOUSE, carrier, year=YEAR)
        manifests.add_shipment(a.db, WAREHOUSE, man["id"], sid)
        manifests.seal(a.db, WAREHOUSE, man["id"])
        manifests.dispatch(a.db, WAREHOUSE, man["id"], "Courier", packages_counted=1)
        ctx = type("Ctx", (), {"db": a.db})()
        dialog = DeliveryDialog(ctx, {"id": COUNTER, "name": "Counter"}, shipments.get_shipment(a.db, sid))
        dialog.receiver.setText("Amina Hassan")
        junk = Path(tempfile.mkdtemp()) / "x.png"
        junk.write_text("not a picture")
        dialog.photo = str(junk)
        self.assertFalse(dialog.submit())
        self.assertEqual(shipments.get_shipment(a.db, sid)["derived_status"], "HANDED_TO_CARRIER", "nothing was recorded")
        dialog.photo = str(self.tiny_jpeg())
        self.assertTrue(dialog.submit())
        self.assertEqual(shipments.get_shipment(a.db, sid)["derived_status"], "DELIVERED")
        self.assertEqual([x["kind"] for x in attachments.for_shipment(a.db, sid)], ["delivery_photo"])
        a.sync()
        self.assertEqual(self.server(f"SELECT count(*) AS n FROM attachments WHERE shipment_id = '{sid}'")[0]["n"], 1)

    def test_the_export_contains_the_files_and_the_backup_and_restore_paths_keep_the_bytes_safe(self):
        a = self.ready()
        sid = self.ready_shipment(a)
        attachment = attachments.add(a.db, COUNTER, sid, self.tiny_jpeg(), "document", "scan")
        a.sync()
        folder = Path(tempfile.mkdtemp())
        counts = export_all(a.db, folder)
        ref = shipments.get_shipment(a.db, sid)["ref"]
        exported = list((folder / "attachments" / ref).glob("document-*"))
        self.assertEqual(len(exported), 1)
        self.assertEqual(exported[0].read_bytes(), attachments.data_of(a.db, a.api, attachment)[1])
        self.assertEqual(counts["attachment files"] >= 1, True)
        self.assertTrue((folder / "attachments.csv").exists())
        rows = admin_call("GET", "backup?table=attachment_files&after=0")[1]["rows"]
        self.assertTrue(rows and all("data" not in r and "bytes" in r for r in rows), "the server backup lists the files but does not carry their bytes")
        # after a server restore the computers send the bytes again
        reseed.queue_all(a.db, COUNTER)
        self.assertEqual(a.rows("SELECT uploaded FROM attachment_files WHERE id = ?", (attachment,))[0]["uploaded"], 0)
        self.assertGreaterEqual(a.engine.upload_files(), 1)
        self.assertEqual(a.rows("SELECT uploaded FROM attachment_files WHERE id = ?", (attachment,))[0]["uploaded"], 1)

    def test_the_phone_shows_the_photo_only_for_its_own_branch_and_only_images(self):
        a = self.ready()
        sid = self.ready_shipment(a)
        photo = attachments.add(a.db, COUNTER, sid, self.tiny_jpeg(), "delivery_photo", "")
        pdf = Path(tempfile.mkdtemp()) / "s.pdf"
        pdf.write_bytes(b"%PDF-1.4\n" + b"x" * 2000)
        document = attachments.add(a.db, COUNTER, sid, pdf, "document", "")
        a.sync()
        self.assertEqual(admin_call("POST", "viewers", {"tenant_id": "S1", "branch_id": "S1-NBO", "id": "photoviewer", "name": "Photo", "pin": "482913"})[0], 200)
        token = get("/api/v1/view/login", method="POST", body={"viewer_id": "photoviewer", "pin": "482913"})[1]["token"]
        auth = {"Authorization": "Bearer " + token}
        detail = get(f"/api/v1/view/shipment?id={sid}", auth)[1]
        self.assertEqual(sorted(x["kind"] for x in detail["attachments"]), ["delivery_photo", "document"])
        shown = get(f"/api/v1/view/attachment?id={photo}", auth)
        self.assertEqual((shown[0], shown[1]["mime"]), (200, "image/jpeg"))
        self.assertEqual(base64.b64decode(shown[1]["data_b64"]), attachments.data_of(a.db, a.api, photo)[1])
        self.assertEqual(get(f"/api/v1/view/attachment?id={document}", auth)[0], 404, "a PDF is not sent to the phone")
        self.assertEqual(get("/api/v1/view/attachment?id=nonsense", auth)[0], 404)
        self.assertEqual(get(f"/api/v1/view/attachment?id={photo}", auth, method="POST", body={})[0], 405)


if __name__ == "__main__":
    unittest.main()
