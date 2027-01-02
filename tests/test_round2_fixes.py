"""Things found on a real computer: one odd server row stopped all syncing; old refusals nagged for ever; the pack dialog had tiny spin arrows; the customers page opened empty."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json
import tempfile
import unittest

from PySide6.QtWidgets import QApplication, QDoubleSpinBox

from app_context import AppContext
from database.queries import customers, shipments
from sync import numbers, problems
from sync.engine import SyncEngine
from tests.helpers import device_id
from ui.dialogs.operations_dialogs import PackDialog
from ui.main_window import MainWindow
from ui.styles.theme_engine import apply_theme

app = QApplication.instance() or QApplication([])


class Round2Tests(unittest.TestCase):
    def setUp(self):
        apply_theme(app, "light")
        self.ctx = AppContext(tempfile.mkdtemp(prefix="r2_"), machine_id=device_id())
        for key, value in (("tenant_id", "T"), ("branch_id", "B"), ("branch_code", "NBO"), ("tenant_name", "X"), ("branch_name", "Nairobi"), ("reference_prefix", "LBC")):
            self.ctx.db.set_setting(key, value)
        with self.ctx.db.get_db(write=True) as conn:
            conn.execute("INSERT INTO users (id, tenant_id, branch_id, name, role, pin_hash, created_at) VALUES ('u1','T','B','Owner','owner','x','x')")
            numbers.add_block(conn, "shipment", self.ctx.year(), 1, 50)

    def test_a_structured_value_from_the_server_is_stored_as_text_and_does_not_stop_syncing(self):
        row = {"id": "s1", "tenant_id": "T", "branch_id": "B", "ref": "LBC-1", "recipient_snapshot": {"name": "Amina"}, "sender_snapshot": "{}", "created_at": "x", "row_rev": 1}
        with self.ctx.db.get_db(write=True) as conn:
            SyncEngine._apply(conn, {"tbl": "shipments", "data": row})
        with self.ctx.db.get_db() as conn:
            stored = conn.execute("SELECT recipient_snapshot FROM shipments WHERE id = 's1'").fetchone()[0]
        self.assertEqual(json.loads(stored), {"name": "Amina"})

    def test_refusals_that_can_never_be_acted_on_clear_themselves(self):
        def reject(detail, created):
            with self.ctx.db.get_db(write=True) as conn:
                conn.execute("INSERT INTO outbox (mutation_id, payload, state, result, created_at) VALUES (?,?, 'rejected', ?, ?)",
                             (detail + created, json.dumps({"op": "user.register", "data": {}}), json.dumps({"detail": detail}), created))
        reject("Unknown operation user.register.", "2999-01-01T00:00:00Z")            # server was out of date: can never succeed
        reject("This user's role may not do that.", "2000-01-01T00:00:00Z")           # very old
        reject("This user's role may not do that.", "2999-01-01T00:00:00Z")           # recent and real: stays
        self.assertEqual(problems.count(self.ctx.db), 3)
        self.assertEqual(problems.tidy(self.ctx.db), 2)
        self.assertEqual([p["reason"] for p in problems.refused(self.ctx.db)], ["This user's role may not do that."])

    def test_the_pack_dialog_has_plain_boxes_with_units_and_room(self):
        cid = customers.create_customer(self.ctx.db, "u1", "Ali", "0700000001")
        made = shipments.create_shipment(self.ctx.db, "u1", cid, {"name": "A", "country": "Kenya"}, [{"weight_g": 1000, "length_mm": 300, "width_mm": 200, "height_mm": 100}] * 2, [], "KES", year=self.ctx.year())
        dialog = PackDialog(self.ctx, {"id": "u1", "role": "owner"}, shipments.get_shipment(self.ctx.db, made["id"]))
        boxes = dialog.table.findChildren(QDoubleSpinBox)
        self.assertEqual(len(boxes), 8)
        self.assertTrue(all(b.buttonSymbols() == QDoubleSpinBox.ButtonSymbols.NoButtons for b in boxes))
        self.assertEqual(sorted({b.suffix() for b in boxes}), [" cm", " kg"])
        self.assertGreaterEqual(dialog.table.rowHeight(0), 50)

    def test_the_customers_page_shows_the_first_customer_and_a_blank_form_stays_blank(self):
        for name, phone in (("Ali Mohamed", "0700000001"), ("Brian Otieno", "0700000002")):
            customers.create_customer(self.ctx.db, "u1", name, phone)
        window = MainWindow(self.ctx)
        window.set_user({"id": "u1", "name": "Owner", "role": "owner"})
        window.go("customers")
        page = window.pages["customers"]
        page.refresh()
        self.assertEqual(page.name.text(), "Ali Mohamed", "not an empty form")
        page.new()
        page.refresh()
        self.assertEqual(page.name.text(), "", "a refresh must not fill in the form someone is starting")
        page.table.selectRow(1)
        self.assertEqual(page.name.text(), "Brian Otieno")


if __name__ == "__main__":
    unittest.main()
