"""The New Shipment page: Ship from, Ship to, and Packaging with the box picture."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PySide6.QtWidgets import QApplication

from app_context import AppContext
from database.queries import customers, shipments
from sync import numbers
from tests.helpers import device_id
from ui.box_widget import BOX_SIZES, BoxWidget, corners
from ui.main_window import MainWindow
from ui.styles.theme_engine import apply_theme

app = QApplication.instance() or QApplication([])
SCREENS = Path(__file__).parent / "_work" / "screens"
SCREENS.mkdir(parents=True, exist_ok=True)


class PageTests(unittest.TestCase):
    def setUp(self):
        self.ctx = AppContext(tempfile.mkdtemp(prefix="nsp_"), machine_id=device_id())
        for key, value in (("tenant_id", "T"), ("branch_id", "B"), ("branch_code", "NBO"), ("tenant_name", "Labuuh Cargo"), ("branch_name", "Nairobi"), ("reference_prefix", "LBC")):
            self.ctx.db.set_setting(key, value)
        with self.ctx.db.get_db(write=True) as conn:
            conn.execute("INSERT INTO users (id, tenant_id, branch_id, name, role, pin_hash, created_at) VALUES ('u1','T','B','Counter','counter','x','x')")
            numbers.add_block(conn, "shipment", self.ctx.year(), 1, 50)
            numbers.add_block(conn, "receipt", self.ctx.year(), 1, 50)
        apply_theme(app, "light")
        self.window = MainWindow(self.ctx)
        self.window.set_user({"id": "u1", "name": "Counter", "role": "counter"})
        self.window.resize(1280, 1100)
        self.window.show()
        self.page = self.window.pages["new_shipment"]
        self.window.go("new_shipment")

    def test_street_address_opens_city_state_and_zip(self):
        block = self.page.sender
        self.assertTrue(block.more.isHidden())
        block.street.setFocus()
        app.processEvents()
        block.street.setText("12 Moi Avenue")
        self.assertFalse(block.more.isHidden())
        self.assertTrue(all(w is not None for w in (block.city, block.state, block.zip)))

    def test_the_extra_address_line_is_added_with_plus_and_removed_with_minus_on_ship_from_only(self):
        block = self.page.sender
        self.assertTrue(block.apt_row.isHidden() and not block.apt_add.isHidden())
        block.apt_add.click()
        self.assertFalse(block.apt_row.isHidden())
        self.assertTrue(block.apt_add.isHidden())
        block.apartment.setText("Flat 4B")
        self.assertEqual(block.values()["apartment"], "Flat 4B")
        block.apt_remove.click()
        self.assertTrue(block.apt_row.isHidden() and not block.apt_add.isHidden())
        self.assertEqual(block.values()["apartment"], "", "taking the line away empties it")
        ship_to = self.page.recipient
        self.assertIsNone(ship_to.apt_add.parent(), "Ship to has no extra-line button at all")
        self.assertFalse(ship_to.apt_add.isVisible())

    def test_only_ship_to_has_the_residential_box_and_a_country(self):
        self.assertIsNone(self.page.sender.residential)
        self.assertIsNone(self.page.sender.country)
        self.assertEqual(self.page.recipient.residential.text(), "This is a residential address")
        self.assertEqual(self.page.recipient.values()["residential"], "")
        self.page.recipient.residential.setChecked(True)
        self.assertEqual(self.page.recipient.values()["residential"], "yes")

    def test_the_box_follows_the_numbers_and_the_right_click_sizes(self):
        editor = self.page.editors[0]
        before = corners(40, 30, 25, 2.0)
        editor.length.setValue(80)
        editor.width.setValue(50)
        editor.height.setValue(50)
        self.assertEqual(editor.box.dims, (80.0, 50.0, 50.0))
        self.assertGreater(abs(corners(80, 50, 50, 2.0)[(1, 0, 0)].x()), abs(before[(1, 0, 0)].x()), "a longer box is drawn longer")
        name, l, w, h = BOX_SIZES[1]
        editor.box.size_picked.emit(l, w, h)                          # what choosing a size from the right-click menu does
        self.assertEqual((editor.length.value(), editor.width.value(), editor.height.value()), (l, w, h))
        self.assertEqual(editor.box.dims, (float(l), float(w), float(h)))
        empty = BoxWidget()
        empty.resize(440, 260)
        self.assertFalse(empty.grab().isNull(), "an empty box still draws, faded")

    def test_the_whole_form_saves_with_the_new_fields(self):
        page = self.page
        page.sender.name.setText("Ali Mohamed")
        page.sender.company.setText("Ali Traders")
        page.sender.email.setText("ali@example.test")
        page.sender.phone.setText("0700 111 222")
        page.sender.street.setText("12 Moi Avenue")
        page.sender.city.setText("Nairobi")
        page.sender.apt_add.click()
        page.sender.apartment.setText("Suite 5")
        page.recipient.name.setText("Amina Hassan")
        page.recipient.street.setText("Hodan district")
        page.recipient.city.setText("Mogadishu")
        page.recipient.zip.setText("00100")
        page.recipient.country.setCurrentText("Somalia")
        page.recipient.residential.setChecked(True)
        editor = page.editors[0]
        editor.weight.setValue(2.5)
        editor.box.size_picked.emit(40, 30, 25)
        page.charges["freight"].setText("1500")
        with mock.patch("ui.tabs.new_shipment_tab.show_saved"):
            self.assertTrue(page.save(), page.message.text())
        s = shipments.get_shipment(self.ctx.db, page.last_saved["id"])
        self.assertEqual((s["recipient"]["country"], s["recipient"]["zip"], s["recipient"]["residential"], s["recipient"]["city"]), ("Somalia", "00100", "yes", "Mogadishu"))
        customer = customers.search(self.ctx.db, "Ali")[0]
        self.assertIn("Suite 5", customer["residence"])
        self.assertIn("12 Moi Avenue", customer["residence"])
        self.assertEqual(page.sender.name.text(), "")
        self.assertTrue(page.sender.more.isHidden() and page.sender.apt_row.isHidden(), "the form folds away after saving")

    def test_the_goods_list_is_inside_each_package_and_payment_can_be_on_delivery(self):
        page = self.page
        editor = page.editors[0]
        self.assertIn("Clothing and textiles", [editor.description.itemText(i) for i in range(editor.description.count())])
        self.assertEqual(editor.description.currentText(), "", "starts unchosen")
        editor.description.setEditText("Clothing and textiles")
        self.assertEqual(page.contents_category(), "Clothing and textiles")
        editor.description.setEditText("my own words")
        self.assertEqual(page.contents_category(), "", "free words are kept on the package but are not a category")
        page.pay_now.setChecked(True)
        page.pay_later.setChecked(True)
        self.assertFalse(page.pay_now.isChecked(), "one payment plan at a time")
        page.sender.name.setText("Ali")
        page.recipient.name.setText("Amina")
        page.recipient.country.setCurrentText("Somalia")
        editor.weight.setValue(1)
        editor.box.size_picked.emit(30, 20, 15)
        page.charges["freight"].setText("800")
        with mock.patch("ui.tabs.new_shipment_tab.show_saved"):
            self.assertTrue(page.save(), page.message.text())
        s = shipments.get_shipment(self.ctx.db, page.last_saved["id"])
        self.assertEqual((s["totals"]["paid_minor"], s["totals"]["balance_minor"]), (0, 80000), "nothing collected: it stays owed")
        self.assertIn("Payment on delivery", s["notes"])
        self.assertFalse(page.pay_later.isChecked(), "cleared for the next one")

    def test_the_form_stays_until_print_or_close_is_pressed(self):
        page = self.page
        page.sender.name.setText("Ali")
        page.recipient.name.setText("Amina")
        page.recipient.country.setCurrentText("Somalia")
        page.editors[0].weight.setValue(1)
        page.editors[0].box.size_picked.emit(30, 20, 15)
        page.charges["freight"].setText("500")
        seen = {}

        def while_dialog_is_open(parent, title, text, on_print):
            seen["name"], seen["text"] = page.sender.name.text(), text
            on_print()                                                  # the person pressed Print A4
        with mock.patch("ui.tabs.new_shipment_tab.show_saved", side_effect=while_dialog_is_open), mock.patch.object(type(page), "print_a4") as printed:
            self.assertTrue(page.save(), page.message.text())
        self.assertEqual(seen["name"], "Ali", "still filled while the choice is open")
        self.assertIn("Print the A4", seen["text"])
        printed.assert_called_once_with(page.last_saved["id"])
        self.assertEqual(page.sender.name.text(), "", "a new shipment starts only after Print or Close")

    def fill(self, **over):
        page = self.page
        page.sender.name.setText("Ali Mohamed")
        page.sender.phone.setText("0700 111 222")
        page.recipient.name.setText(over.get("recipient", "Amina"))
        page.recipient.country.setCurrentText("Somalia")
        page.editors[0].weight.setValue(over.get("weight", 2))
        page.editors[0].box.size_picked.emit(30, 20, 15)
        page.charges["freight"].setText(over.get("freight", "1000"))

    def test_a_refused_save_creates_nothing(self):
        """A failed attempt must not leave a customer (or a shipment) behind: retrying used to pile up copies."""
        page = self.page
        for bad in ({"recipient": ""}, {"weight": 0}):
            self.fill(**bad)
            with mock.patch("ui.tabs.new_shipment_tab.show_saved"):
                self.assertFalse(page.save())
        self.assertEqual(customers.search(self.ctx.db, "Ali"), [])
        page.clear()
        self.fill()
        page.charges["discount"].setText("5000")
        with mock.patch("ui.tabs.new_shipment_tab.show_saved"):
            self.assertFalse(page.save())
        self.assertIn("discount", page.message.text().lower())
        self.assertEqual((customers.search(self.ctx.db, "Ali"), shipments.list_shipments(self.ctx.db)), ([], []))

    def test_a_payment_problem_is_found_before_anything_is_saved_and_never_doubles_the_shipment(self):
        page = self.page
        self.fill()
        page.pay_now.setChecked(True)
        page.pay_currency.setCurrentText("USD")
        page.pay_amount.setText("5")                                    # another currency and no rate
        with mock.patch("ui.tabs.new_shipment_tab.show_saved"):
            self.assertFalse(page.save())
        self.assertIn("rate", page.message.text())
        self.assertEqual(shipments.list_shipments(self.ctx.db), [], "nothing was created")
        page.pay_rate.setText("130")
        with mock.patch("ui.tabs.new_shipment_tab.show_saved") as shown:
            self.assertTrue(page.save(), page.message.text())
        self.assertEqual(len(shipments.list_shipments(self.ctx.db)), 1)
        self.assertEqual(len(customers.search(self.ctx.db, "Ali")), 1)
        self.assertNotIn("NOT recorded", shown.call_args[0][2])

    def test_it_looks_right(self):
        self.page.sender.street.setText("12 Moi Avenue")
        self.page.editors[0].box.size_picked.emit(40, 30, 25)
        app.processEvents()
        self.window.grab().save(str(SCREENS / "new_shipment_v2.png"))
        self.assertFalse(self.window.grab().isNull())


if __name__ == "__main__":
    unittest.main()
