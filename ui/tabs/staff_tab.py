from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLineEdit, QPushButton, QVBoxLayout, QWidget

from database.queries import staff
from database.queries.permissions import NotAllowed
from ui.dialogs.management_dialogs import ROLE_NAMES
from ui.styles.theme_engine import show_info
from ui.tabs.common import clear_layout, make_table
from ui.widgets import label, page_layout, panel
from PySide6.QtWidgets import QTableWidgetItem
from PySide6.QtCore import Qt


def pill(text: str, kind: str):
    widget = label(f" {text} ", kind)
    widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return widget


class StaffTab(QWidget):
    """Add people, change their role, switch them off and on, give a temporary PIN: all on one page."""

    def __init__(self, ctx, window):
        super().__init__()
        self.ctx, self.window, self.people = ctx, window, []
        layout = page_layout(self)
        layout.addWidget(label("Everyone who works at this branch. People are switched off, never deleted, so the records they made stay.", "pageSub"))
        form, box = panel("Add a person")
        line = QHBoxLayout()
        self.name = QLineEdit()
        self.name.setPlaceholderText("Full name")
        self.role = QComboBox()
        self.add_button = QPushButton("Add person")
        self.add_button.setObjectName("primary")
        self.add_button.clicked.connect(self.add)
        line.addWidget(self.name, 3)
        line.addWidget(self.role, 1)
        line.addWidget(self.add_button)
        box.addLayout(line)
        self.message = label("", "hint")
        self.message.setWordWrap(True)
        box.addWidget(self.message)
        layout.addWidget(form)
        listing, inner = panel("People")
        self.table = make_table(["Name", "Role", "Status", "PIN", "Actions"], [230, 150, 110, 100, 260])
        self.table.setMinimumHeight(260)
        self.table.setAlternatingRowColors(True)
        inner.addWidget(self.table)
        layout.addWidget(listing, 1)

    def refresh(self) -> None:
        user = self.window.user or {}
        self.role.clear()
        for key, name in ROLE_NAMES.items():
            if key != "owner" or user.get("role") == "owner":
                self.role.addItem(name, key)
        self.people = staff.list_staff(self.ctx.db)
        self.table.setRowCount(len(self.people))
        for r, p in enumerate(self.people):
            active = p["status"] == "active"
            self.table.setItem(r, 0, QTableWidgetItem(p["name"]))
            self.table.setCellWidget(r, 1, self._role_box(p, user))
            self.table.setCellWidget(r, 2, pill("Working" if active else "Switched off", "pillGreen" if active else "pillGrey"))
            self.table.setCellWidget(r, 3, pill("set" if not p["no_pin"] else "not set", "pillBlue" if not p["no_pin"] else "pillAmber"))
            cell = QWidget()
            h = QHBoxLayout(cell)
            h.setContentsMargins(4, 2, 4, 2)
            toggle = QPushButton("Switch off" if active else "Switch on")
            toggle.setObjectName("smallAction")
            toggle.clicked.connect(lambda _=False, i=p["id"], a=active: self._do(staff.set_active, i, not a))
            pin = QPushButton("Temporary PIN")
            pin.setObjectName("smallAction")
            pin.clicked.connect(lambda _=False, i=p["id"], n=p["name"]: self.temp_pin(i, n))
            h.addWidget(toggle)
            h.addWidget(pin)
            h.addStretch()
            self.table.setCellWidget(r, 4, cell)
            self.table.setRowHeight(r, 40)

    def _role_box(self, person: dict, user: dict) -> QComboBox:
        box = QComboBox()
        for key, name in ROLE_NAMES.items():
            box.addItem(name, key)
        box.setCurrentIndex(max(0, box.findData(person["role"])))
        box.setEnabled(person["id"] != user.get("id") and (user.get("role") == "owner" or person["role"] != "owner"))
        box.currentIndexChanged.connect(lambda _=0, b=box, i=person["id"]: self._do(staff.set_role, i, b.currentData()))
        return box

    def _do(self, action, *args) -> None:
        try:
            action(self.ctx.db, self.window.user["id"], *args)
            self.message.setText("")
        except (ValueError, NotAllowed) as error:
            self.message.setText(str(error))
        self.window.data_changed()

    def add(self) -> None:
        try:
            uid = staff.add_staff(self.ctx.db, self.window.user["id"], self.name.text(), self.role.currentData())
            pin = self.ctx.accounts.reset_for(self.window.user["id"], uid)
        except (ValueError, NotAllowed) as error:
            self.message.setText(str(error))
            return
        who = " ".join(self.name.text().split())
        self.name.clear()
        self.message.setText("")
        self.window.data_changed()
        show_info(self, "Person added", f"Temporary PIN for {who}: {pin}\n\nTell them privately. They choose their own PIN the first time they sign in.")

    def temp_pin(self, person_id: str, name: str) -> None:
        try:
            pin = self.ctx.accounts.reset_for(self.window.user["id"], person_id)
        except (ValueError, NotAllowed) as error:
            self.message.setText(str(error))
            return
        show_info(self, "Temporary PIN", f"Temporary PIN for {name}: {pin}\n\nTell them privately. They choose a new PIN when they next sign in.")
        self.window.data_changed()
