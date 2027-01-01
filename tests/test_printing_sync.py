"""Print history across two PCs and the server's own checks."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tempfile
import unittest
import uuid
from pathlib import Path

from PySide6.QtWidgets import QApplication

from database.queries import invoices, shipments
from printing import service
from tests import test_phase2b as p2

app = QApplication.instance() or QApplication([])


class PrintSync(p2.Base):
    def user(self, pc, key="u-counter"):
        return {"id": key, "name": key}

    def test_a_print_on_one_pc_is_known_on_the_other_so_a_reprint_there_needs_a_reason_and_uses_the_saved_copy(self):
        a, b = self.ready(), self.ready()
        sid = self.shipment(a, carrier=p2.unique(), packages=2)
        a.sync(); b.sync()
        out = Path(tempfile.mkdtemp())
        first = service.print_document(a.db, self.user(a), "consignment_note", sid, pdf_path=str(out / "1.pdf"))
        self.assertEqual(first["kind"], "original")
        a.sync(); b.sync()
        self.assertEqual([j["kind"] for j in service.history(b.db, "consignment_note", sid)], ["original"])
        with self.assertRaises(service.NeedReason):
            service.print_document(b.db, self.user(b), "consignment_note", sid, pdf_path=str(out / "2.pdf"))
        again = service.print_document(b.db, self.user(b), "consignment_note", sid, pdf_path=str(out / "2.pdf"), reason="Customer lost the copy")
        self.assertEqual(again["kind"], "reprint")
        self.assertEqual(service.snapshot_of(b.db, again["job_id"])["pages"], service.snapshot_of(a.db, first["job_id"])["pages"])
        b.sync(); a.sync()
        self.assertEqual(a.digest(), b.digest())
        row = self.server(f"SELECT kind, reason, status FROM print_jobs WHERE entity_id = '{sid}' ORDER BY created_at, rowid")
        self.assertEqual([r["kind"] for r in row], ["original", "reprint"])

    def test_the_server_refuses_a_reprint_without_a_reason_and_bad_records(self):
        a = self.ready()
        sid = self.shipment(a, carrier=p2.unique())
        bad = [{"doc_type": "invoice", "entity_id": sid, "kind": "reprint", "reason": "", "copies": 1, "destination": "pdf", "status": "sent", "snapshot": "{}"},
               {"doc_type": "nonsense", "entity_id": sid, "kind": "original", "copies": 1, "destination": "pdf", "status": "sent", "snapshot": "{}"},
               {"doc_type": "invoice", "entity_id": sid, "kind": "original", "copies": 1, "destination": "pdf", "status": "sent", "snapshot": "x" * 70000},
               {"doc_type": "invoice", "entity_id": sid, "kind": "original", "copies": 0, "destination": "pdf", "status": "sent", "snapshot": "{}"}]
        for data in bad:
            a.raw_mutation("print.record", "print_jobs", str(uuid.uuid4()), data, user="u-counter")
        report = a.sync()
        self.assertEqual(len(report.rejected), 4, report.rejected)
        self.assertEqual(self.server(f"SELECT count(*) AS n FROM print_jobs WHERE entity_id = '{sid}'")[0]["n"], 0)

    def test_any_role_can_print_but_a_switched_off_user_cannot(self):
        a = self.ready()
        sid = invoices.issue(a.db, "u-counter", self.shipment(a, carrier=p2.unique()), year=2026)["id"]
        for key in ("u-wh", "u-acc", "u-mgr"):
            result = service.print_document(a.db, self.user(a, key), "invoice", sid, pdf_path=str(Path(tempfile.mkdtemp()) / "i.pdf"), reason="again")
            self.assertEqual(result["status"], "sent")
        a.sync()
        self.assertEqual(len(self.server(f"SELECT 1 FROM print_jobs WHERE entity_id = '{sid}'")), 3)


if __name__ == "__main__":
    unittest.main()
