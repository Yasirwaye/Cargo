"""The white and the dark look, the button that switches them, and the simpler New Shipment page."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tempfile
import unittest

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication

from app_context import AppContext
from sync import numbers
from tests.helpers import device_id
from ui.main_window import MainWindow
from ui.styles import theme_engine
from ui.styles.theme_engine import Palette, apply_theme

app = QApplication.instance() or QApplication([])


def brightness(image, x=640, y=450) -> int:
    c = QColor(image.pixel(x, y))
    return (c.red() + c.green() + c.blue()) // 3


class ThemeTests(unittest.TestCase):
    def setUp(self):
        self.ctx = AppContext(tempfile.mkdtemp(prefix="theme_"), machine_id=device_id())
        for key, value in (("tenant_id", "T"), ("branch_id", "B"), ("branch_code", "NBO"), ("tenant_name", "Labuuh Cargo"), ("branch_name", "Nairobi")):
            self.ctx.db.set_setting(key, value)
        with self.ctx.db.get_db(write=True) as conn:
            for role in ("counter", "manager"):
                conn.execute("INSERT INTO users (id, tenant_id, branch_id, name, role, created_at) VALUES (?,?,?,?,?,'x')", (f"u-{role}", "T", "B", role.title(), role))
            numbers.add_block(conn, "shipment", self.ctx.year(), 1, 50)
        apply_theme(app, "dark")

    def tearDown(self):
        apply_theme(app, "dark")

    def window(self, role="manager"):
        window = MainWindow(self.ctx)
        window.set_user({"id": f"u-{role}", "name": role.title(), "role": role})
        window.resize(1280, 900)
        return window

    def test_each_theme_paints_every_page_with_its_own_colours_and_the_switch_is_remembered(self):
        window = self.window()
        self.assertEqual(window.theme_button.text().strip(), "White theme")                      # it offers what it would switch to
        dark = window.grab().toImage()
        self.assertLess(brightness(dark), 60)
        window.toggle_theme()
        self.assertEqual((Palette.name, window.theme_button.text().strip(), self.ctx.db.get_setting("theme")), ("light", "Dark theme", "light"))
        for tab in window.pages.values():
            window.tabs.setCurrentWidget(tab)
            tab.refresh() if hasattr(tab, "refresh") else None
            self.assertGreater(brightness(window.grab().toImage()), 200, "the white theme has a light page")
        self.assertIn("#F5C542", theme_engine.stylesheet(), "the main button is yellow in the white theme")
        window.toggle_theme()
        self.assertEqual((Palette.name, self.ctx.db.get_setting("theme")), ("dark", "dark"))
        self.assertIn("#00E5FF", theme_engine.stylesheet())
        self.assertLess(brightness(window.grab().toImage()), 60)

    def test_the_colours_are_one_complete_set_per_theme(self):
        self.assertEqual(set(theme_engine.THEMES["dark"]), set(theme_engine.THEMES["light"]))
        for name, colours in theme_engine.THEMES.items():
            for key, value in colours.items():
                self.assertRegex(value, r"^#[0-9A-Fa-f]{6}$", f"{name}.{key}")
        self.assertEqual(theme_engine.set_theme("nonsense"), "dark")

    def test_new_shipment_is_one_column_of_steps_and_the_optional_parts_fold_away(self):
        apply_theme(app, "light")
        window = self.window("counter")
        page = window.pages["new_shipment"]
        window.tabs.setCurrentWidget(page)
        self.assertTrue(page.carrier_box.isHidden() and page.pay_box.isHidden(), "carrier and payment are out of the way until they are needed")
        page.pay_now.setChecked(True)
        page.booked.setChecked(True)
        self.assertFalse(page.carrier_box.isHidden() or page.pay_box.isHidden())
        page.clear()
        self.assertTrue(page.carrier_box.isHidden() and page.pay_box.isHidden() and not page.booked.isChecked() and not page.pay_now.isChecked())
        page.pay_amount.setText("100")                                                  # typing (or filling in by a program) opens the part by itself
        page.tracking.setText("TRK1")
        self.assertTrue(page.pay_now.isChecked() and page.booked.isChecked())
        self.assertEqual((page.category.currentText(), page.carrier.currentText() if not page.booked.isChecked() else "x"), ("", "x"), "goods start unchosen")
        page.add_package()
        self.assertEqual(page.packages.rowCount(), 2)
        self.assertEqual(page.packages.cellWidget(0, 0).suffix(), " kg")
        self.assertEqual(page.packages.cellWidget(0, 1).suffix(), " cm")
        self.assertEqual(page.packages.maximumHeight(), page.packages.minimumHeight())
        labels = [w.text() for w in page.findChildren(type(page.chosen))]
        for step in ("Who is sending it?", "Where is it going?", "Packages", "What is inside?", "Price", "Payment"):
            self.assertIn(step, labels)
        window.grab().save(str(__import__("pathlib").Path(__file__).parent / "_work" / "screens" / "new_shipment_white.png"))


if __name__ == "__main__":
    unittest.main()
