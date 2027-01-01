"""The left-hand navigation: a stack of pages that behaves like the old row of tabs (so the rest of the program is unchanged), and the sidebar that shows it."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QStackedWidget, QVBoxLayout, QWidget

from ui import icons
from ui.styles.theme_engine import Palette

# tab id -> (icon, group). Groups give the sidebar its short headings.
NAV = {
    "home": ("home", ""), "new_shipment": ("new", "WORK"), "shipments": ("box", "WORK"), "operations": ("clipboard", "WORK"), "dispatch": ("truck", "WORK"), "customers": ("users", "WORK"),
    "balances": ("wallet", "MONEY"), "day_close": ("cash", "MONEY"), "reports": ("chart", "MONEY"),
    "review": ("flag", "CONTROL"), "staff": ("staff", "CONTROL"), "company": ("building", "CONTROL"), "subscription": ("card", "CONTROL"), "management": ("gear", "CONTROL"),
}


class NavStack(QStackedWidget):
    """Pages with titles, like a QTabWidget without its tab bar: addTab, clear, tabText, setCurrentWidget and currentChanged all work the same."""
    changed = Signal()

    def __init__(self):
        super().__init__()
        self._titles, self._ids = [], []

    def addTab(self, widget: QWidget, title: str, tab_id: str = "") -> int:
        self._titles.append(title)
        self._ids.append(tab_id)
        index = self.addWidget(widget)
        self.changed.emit()
        return index

    def clear(self) -> None:
        self.blockSignals(True)
        while self.count():
            widget = self.widget(0)
            self.removeWidget(widget)
            widget.deleteLater()
        self.blockSignals(False)
        self._titles, self._ids = [], []
        self.changed.emit()

    def tabText(self, index: int) -> str:
        return self._titles[index]

    def tabId(self, index: int) -> str:
        return self._ids[index]

    def entries(self) -> list:
        return list(zip(range(len(self._titles)), self._titles, self._ids))


class Sidebar(QFrame):
    """Brand at the top, the pages in groups, and who is signed in at the bottom."""

    def __init__(self, stack: NavStack, company: str, branch: str, on_theme, on_sign_out):
        super().__init__()
        self.setObjectName("sidebar")
        self.setFixedWidth(232)
        self.stack, self.buttons = stack, {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 14, 0, 10)
        layout.setSpacing(0)
        brand = QHBoxLayout()
        brand.setContentsMargins(14, 0, 14, 0)
        self.mark = QLabel((company[:1] or "L").upper())
        self.mark.setObjectName("brandMark")
        names = QVBoxLayout()
        names.setSpacing(0)
        self.name, self.sub = QLabel(company), QLabel(branch)
        self.name.setObjectName("brandName")
        self.sub.setObjectName("brandSub")
        names.addWidget(self.name)
        names.addWidget(self.sub)
        brand.addWidget(self.mark)
        brand.addLayout(names, 1)
        layout.addLayout(brand)
        line = QFrame()
        line.setObjectName("sidebarLine")
        layout.addSpacing(12)
        layout.addWidget(line)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.items = QWidget()
        self.items.setStyleSheet("background: transparent;")
        self.item_layout = QVBoxLayout(self.items)
        self.item_layout.setContentsMargins(0, 4, 0, 4)
        self.item_layout.setSpacing(0)
        self.scroll.setWidget(self.items)
        layout.addWidget(self.scroll, 1)
        foot = QFrame()
        foot.setObjectName("sidebarLine")
        layout.addWidget(foot)
        layout.addSpacing(8)
        who = QHBoxLayout()
        who.setContentsMargins(14, 0, 14, 0)
        self.avatar = QLabel("")
        self.avatar.setObjectName("avatar")
        text = QVBoxLayout()
        text.setSpacing(0)
        self.user_name, self.user_role = QLabel("Not signed in"), QLabel("")
        self.user_name.setObjectName("userName")
        self.user_role.setObjectName("brandSub")
        text.addWidget(self.user_name)
        text.addWidget(self.user_role)
        who.addWidget(self.avatar)
        who.addLayout(text, 1)
        layout.addLayout(who)
        layout.addSpacing(6)
        self.theme_button = QPushButton("")
        self.theme_button.setObjectName("navFoot")
        self.theme_button.clicked.connect(lambda: on_theme())
        self.sign_out_button = QPushButton("  Sign out")
        self.sign_out_button.setObjectName("navFoot")
        self.sign_out_button.clicked.connect(lambda: on_sign_out())
        layout.addWidget(self.theme_button)
        layout.addWidget(self.sign_out_button)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        stack.changed.connect(self.rebuild)
        stack.currentChanged.connect(self.highlight)

    def set_user(self, user) -> None:
        name = (user or {}).get("name", "Not signed in")
        self.user_name.setText(name)
        self.user_role.setText((user or {}).get("role", "").title())
        self.avatar.setText("".join(part[:1] for part in name.split()[:2]).upper() if user else "")
        self.sign_out_button.setVisible(bool(user))
        self.avatar.setVisible(bool(user))

    def refresh_icons(self) -> None:
        for tab_id, button in self.buttons.items():
            name = NAV.get(tab_id, ("box", ""))[0]
            button.setIcon(icons.icon(name, Palette.SIDEBAR_ACCENT if button.isChecked() else Palette.SIDEBAR_TEXT, 18))
        self.theme_button.setIcon(icons.icon("sun" if Palette.name == "dark" else "moon", Palette.SIDEBAR_TEXT, 16))
        self.sign_out_button.setIcon(icons.icon("logout", Palette.SIDEBAR_TEXT, 16))

    def rebuild(self) -> None:
        while self.item_layout.count():
            item = self.item_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.setParent(None)
                widget.deleteLater()
        for button in list(self.group.buttons()):
            self.group.removeButton(button)
        self.buttons = {}
        group = None
        order = ["", "WORK", "MONEY", "CONTROL"]
        for index, title, tab_id in sorted(self.stack.entries(), key=lambda e: order.index(NAV.get(e[2], ("", ""))[1])):        # grouped under their headings; the order inside a group is kept
            heading = NAV.get(tab_id, ("box", ""))[1]
            if heading != group and heading:
                header = QLabel(heading)
                header.setObjectName("navGroup")
                self.item_layout.addWidget(header)
            group = heading
            button = QPushButton("  " + title)
            button.setObjectName("nav")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _=False, i=index: self.stack.setCurrentIndex(i))
            self.group.addButton(button)
            self.buttons[tab_id] = button
            self.item_layout.addWidget(button)
        self.item_layout.addStretch(1)
        self.highlight()

    def highlight(self, _=None) -> None:
        current = self.stack.tabId(self.stack.currentIndex()) if self.stack.count() else ""
        for tab_id, button in self.buttons.items():
            button.setChecked(tab_id == current)
        self.refresh_icons()
