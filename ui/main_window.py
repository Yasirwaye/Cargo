"""Main window: header, role-based tabs, the lock overlay and the sync label."""
import json
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QApplication, QFileDialog, QHBoxLayout, QLabel, QMainWindow, QVBoxLayout, QWidget

import config
from licensing import remember
from licensing.export import export_all
from sync import problems
from sync.cycle import CycleResult, describe
from sync.engine import RULES
from ui.lock_notice import LockNotice
from ui.styles.theme_engine import Palette, apply_theme, show_error, show_info
from ui.nav import NavStack, Sidebar
from ui.tabs.balances_tab import BalancesTab
from ui.tabs.company_tab import CompanyTab
from ui.tabs.home_tab import HomeTab
from ui.tabs.staff_tab import StaffTab
from ui.tabs.subscription_tab import SubscriptionTab
from ui.tabs.customers_tab import CustomersTab
from ui.tabs.dayclose_tab import DayCloseTab
from ui.tabs.dispatch_tab import DispatchTab
from ui.tabs.management_tab import ManagementTab
from ui.tabs.new_shipment_tab import NewShipmentTab
from ui.tabs.operations_tab import OperationsTab
from ui.tabs.placeholder import PlaceholderTab
from ui.tabs.reports_tab import ReportsTab
from ui.tabs.review_tab import ReviewTab
from ui.tabs.shipments_tab import ShipmentsTab
from ui.widgets import button, colour, label

TABS = {
    "home": ("Home", HomeTab), "staff": ("Staff", StaffTab), "company": ("Company", CompanyTab), "subscription": ("Subscription", SubscriptionTab),
    "new_shipment": ("New Shipment", NewShipmentTab), "shipments": ("Shipments", ShipmentsTab), "balances": ("Balances", BalancesTab),
    "customers": ("Customers", CustomersTab), "review": ("Review", ReviewTab),
    "dispatch": ("Dispatch", DispatchTab), "operations": ("Operations", OperationsTab), "day_close": ("Day closing", DayCloseTab),
    "reports": ("Reports", ReportsTab),
}


class MainWindow(QMainWindow):
    sync_requested = Signal()

    def __init__(self, ctx):
        super().__init__()
        self.ctx, self.user, self.last_result = ctx, None, None
        self.resize(1280, 800)
        self.setMinimumSize(1024, 680)
        central = QWidget()
        self.setCentralWidget(central)
        outer = QHBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.tabs = NavStack()
        self.sidebar = Sidebar(self.tabs, ctx.tenant_name or "Labuuh Cargo", ctx.branch_name or "", self.toggle_theme, self.sign_out)
        self.theme_button, self.sign_out_button = self.sidebar.theme_button, self.sidebar.sign_out_button
        outer.addWidget(self.sidebar)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(22, 12, 22, 0)
        layout.setSpacing(6)
        outer.addWidget(content, 1)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 4)
        header.setSpacing(14)
        self.title_label = label("", "pageTitle")
        self.user_label = label("", "caption")
        self.user_label.hide()
        self.clock_label = label("", "caption")
        self.sync_text = QLabel("Not synced yet")
        self.licence_label = QLabel("")
        self.refused_label = QLabel("")
        header.addWidget(self.title_label)
        header.addStretch()
        for widget in (self.refused_label, self.licence_label, self.sync_text, self.clock_label):
            header.addWidget(widget)
        layout.addLayout(header)

        self.banner = QLabel("")
        self.banner.setWordWrap(True)
        self.banner.hide()
        layout.addWidget(self.banner)
        layout.addWidget(self.tabs, 1)
        self.content = content
        self.lock = LockNotice(ctx.machine_id, content)
        self.lock.check_requested.connect(self.sync_requested.emit)
        self.lock.export_requested.connect(self.export_data)
        self.lock.hide()
        self.signed_out = False
        self.pages = {}
        self.read_only = False
        self.tabs.currentChanged.connect(lambda _: self._page_changed())

        self._clock = QTimer(self)
        self._clock.timeout.connect(self._tick)
        self._clock.start(1000)
        self._tick()
        self._theme_button_text()
        self.set_user(None)
        self.refresh_licence()

    # ---- who is signed in ---------------------------------------------------------------------------------------
    def set_user(self, user) -> None:
        self.user = user
        self.user_label.setText(f"{user['name']} ({user['role']})" if user else "Not signed in")
        self.sidebar.set_user(user)
        self.tabs.clear()
        self.management = None
        self.pages = {}
        features = self.ctx.licence.features() if self.ctx.licence else {}
        for tab_id in (RULES["tabs"].get(user["role"], []) if user else []):
            if tab_id in features and features[tab_id] is False:           # the owner of the platform switched this part off for this company
                continue
            if tab_id == "management":
                self.management = ManagementTab(self.ctx, self)
                self.tabs.addTab(self.management, "Management", "management")
            elif len(TABS[tab_id]) == 2:
                title, page = TABS[tab_id]
                self.pages[tab_id] = page(self.ctx, self)
                self.tabs.addTab(self.pages[tab_id], title, tab_id)
            else:
                title, phase, description = TABS[tab_id]
                self.tabs.addTab(PlaceholderTab(title, phase, description), title, tab_id)
        if self.tabs.count():
            self.tabs.setCurrentIndex(0)                                        # every role lands on Home (or its first page)
        self._place_lock()

    def _page_changed(self) -> None:
        remember.touch(self.ctx.db, self.ctx.clock)
        self.title_label.setText(self.tabs.tabText(self.tabs.currentIndex()) if self.tabs.count() else "")
        self._refresh_current()

    def go(self, tab_id: str) -> None:
        """Open a page by its id (used by Home's shortcuts)."""
        if tab_id == "management" and self.management:
            self.tabs.setCurrentWidget(self.management)
        elif tab_id in self.pages:
            self.tabs.setCurrentWidget(self.pages[tab_id])

    def _refresh_current(self) -> None:
        page = self.tabs.currentWidget()
        if page is not None and hasattr(page, "refresh"):
            page.refresh()

    def data_changed(self) -> None:
        """Something was saved on this PC: refresh what is on screen and ask the background sync to send it soon."""
        remember.touch(self.ctx.db, self.ctx.clock)
        self._refresh_current()
        self.refresh_refused()
        self.sync_requested.emit()

    def open_shipment(self, shipment_id: str) -> None:
        page = self.pages.get("shipments")
        if page:
            self.tabs.setCurrentWidget(page)
            page.open_shipment(shipment_id)

    def sign_out(self) -> None:
        remember.forget(self.ctx.db)                 # signing out always ends "keep me signed in"
        self.signed_out = True
        self.set_user(None)

    def tab_titles(self) -> list:
        return [self.tabs.tabText(i) for i in range(self.tabs.count())]

    # ---- the header -------------------------------------------------------------------------------------------
    def _tick(self) -> None:
        self.clock_label.setText(datetime.now().strftime("%a %d %b %Y, %I:%M %p"))

    def apply_cycle(self, result: CycleResult) -> None:
        self.last_result = result
        text, name = describe(result)
        self.sync_text.setText(text)
        colour(self.sync_text, name)
        self.refresh_licence()
        self.refresh_refused()
        self.lock.show_checked(self.ctx.licence.current().name in ("LOCKED", "INVALID", "NO_LICENCE", "WRONG_DATE"), result.online)
        self._refresh_current()

    def refresh_refused(self) -> None:
        count = problems.count(self.ctx.db)
        self.refused_label.setText(f"{count} change(s) refused: see Management" if count else "")
        colour(self.refused_label, "DANGER")

    def refresh_licence(self) -> None:
        state = self.ctx.licence.current() if self.ctx.licence else None
        if state is None:
            return
        self.licence_label.setText(state.label)
        colour(self.licence_label, "WARNING" if state.name in ("DUE_SOON", "GRACE") else "DANGER")
        self.read_only = not state.can["create"]
        self.banner.hide()
        self.lock.hide()
        if state.name in ("DUE_SOON", "GRACE"):
            self._banner(state.message, Palette.WARNING)
        elif not state.can["create"]:
            if state.can["view"]:                                           # lock level A: look but do not touch
                self._banner(f"Read only: {state.message} You can look at everything, print copies and export your data.", Palette.DANGER_FILL)
            else:                                                           # lock level B: export only
                self.lock.set_state(state, self.ctx.db.get_setting("support_phone"))
                self.lock.show()
                self._place_lock()
        self.server_restore_notice()

    def toggle_theme(self) -> None:
        """White <-> dark look, remembered on this computer (the setting `theme`)."""
        new = "dark" if Palette.name == "light" else "light"
        apply_theme(QApplication.instance(), new)
        self.ctx.db.set_setting("theme", new)
        self._theme_button_text()
        self.refresh_licence()
        self.sidebar.refresh_icons()
        self._refresh_current()

    def _theme_button_text(self) -> None:
        self.theme_button.setText("  Dark theme" if Palette.name == "light" else "  White theme")
        self.sidebar.refresh_icons()

    def server_restore_notice(self) -> None:
        """If the server's database was rebuilt from a backup, say so until a manager has dealt with it (Management > Re-send all my data)."""
        with self.ctx.db.get_db() as conn:
            row = conn.execute("SELECT value FROM sync_state WHERE key = 'server_restored_at'").fetchone()
            handled = conn.execute("SELECT value FROM sync_state WHERE key = 'server_restore_handled'").fetchone()
        if row and (not handled or handled["value"] < row["value"]) and self.banner.isHidden():
            self._banner("The server was restored from a backup. If you made changes recently, a manager should open Management and press 'Re-send all my data to the server'.", Palette.WARNING)

    def _banner(self, text: str, background: str) -> None:
        self.banner.setText(text)
        fill, ink = ("#F5C542", "#1F1A16") if background == Palette.WARNING else (background, "#FFFFFF")          # a yellow warning with dark text, a red one with white text, in both themes
        self.banner.setStyleSheet(f"background-color: {fill}; color: {ink}; padding: 6px 12px; border-radius: 6px; font-weight: bold;")
        self.banner.show()

    def _place_lock(self) -> None:
        self.lock.setGeometry(self.tabs.geometry())      # the lock covers the page area only; the sidebar stays
        self.lock.raise_()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        QTimer.singleShot(0, self._place_lock)

    # ---- sync on request ----------------------------------------------------------------------------------------
    def sync_now(self) -> None:
        self.sync_text.setText("Syncing...")
        self.sync_requested.emit()

    # ---- export: allowed in every state --------------------------------------------------------------------------
    def export_data(self, folder: str = None, quiet: bool = False) -> dict:
        folder = folder or QFileDialog.getExistingDirectory(self, "Choose where to save your data")
        if not folder:
            return {}
        target = Path(folder) / f"LabuuhCargo-export-{datetime.now():%Y%m%d-%H%M%S}"
        try:
            counts = export_all(self.ctx.db, target)
        except Exception as error:  # noqa: BLE001
            show_error(self, "Export", f"The data could not be exported.\n{error}")
            return {}
        if not quiet:
            show_info(self, "Export", f"Your data was saved in:\n{target}\n\n" + "\n".join(f"{t}: {n}" for t, n in counts.items()))
        return counts
