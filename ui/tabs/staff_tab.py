from PySide6.QtWidgets import QComboBox, QHBoxLayout, QHeaderView, QLineEdit, QPushButton, QVBoxLayout, QWidget

from database.queries import staff
from database.queries.permissions import NotAllowed
from ui.dialogs.management_dialogs import ROLE_NAMES
from ui.styles.theme_engine import show_info
from ui.tabs.common import clear_layout, make_table
from ui.widgets import label, page_layout, panel
from PySide6.QtWidgets import QTableWidgetItem
from PySide6.QtCore import Qt


def pill(text: str, kind: str):
    """A small coloured tag that keeps its own size inside a table cell (not stretched to fill it)."""
    tag = label(f" {text} ", kind)
    tag.setAlignment(Qt.AlignmentFlag.AlignCenter)
    holder = QWidget()
    inner = QHBoxLayout(holder)
    inner.setContentsMargins(4, 0, 4, 0)
    inner.addWidget(tag)
    inner.addStretch(1)
    return holder


class StaffTab(QWidget):
    """Add people, change their role, switch them off and on, give a temporary password: all on one page."""

    def __init__(self, ctx, window):
        super().__init__()
        self.ctx, self.window, self.people = ctx, window, []
        layout = page_layout(self)
        layout.addWidget(label("Everyone who works at this branch. People are switched off, never deleted, so the records they made stay.", "pageSub"))
        form, box = panel("Add a person")
        line = QHBoxLayout()
        self.name = QLineEdit()
        self.name.setPlaceholderText("Full name")
        self.email = QLineEdit()
        self.email.setPlaceholderText("Email address")
        self.role = QComboBox()
        self.add_button = QPushButton("Add person")
        self.add_button.setObjectName("primary")
        self.add_button.clicked.connect(self.add)
        line.addWidget(self.name, 3)
        line.addWidget(self.email, 3)
        line.addWidget(self.role, 1)
        line.addWidget(self.add_button)
        box.addLayout(line)
        self.message = label("", "hint")
        self.message.setWordWrap(True)
        box.addWidget(self.message)
        layout.addWidget(form)
        listing, inner = panel("People")
        self.table = make_table(["Name", "Email", "Role", "Status", "Password", "Actions"], [170, 220, 140, 120, 90, 250])
        self.table.setMinimumHeight(260)
        self.table.setAlternatingRowColors(True)
        header = self.table.horizontalHeader()                         # names and emails share the spare room; the small columns keep what they need
        for column, mode in enumerate((QHeaderView.ResizeMode.Stretch, QHeaderView.ResizeMode.Stretch, QHeaderView.ResizeMode.ResizeToContents, QHeaderView.ResizeMode.ResizeToContents,
                                       QHeaderView.ResizeMode.ResizeToContents, QHeaderView.ResizeMode.ResizeToContents)):
            header.setSectionResizeMode(column, mode)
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
            waiting = p["approval"] == "pending"
            self.table.setItem(r, 0, QTableWidgetItem(p["name"]))
            self.table.setItem(r, 1, QTableWidgetItem(p["email"] or "no email yet"))
            self.table.setCellWidget(r, 2, self._role_box(p, user))
            self.table.setCellWidget(r, 3, pill("Waiting for approval" if waiting else ("Working" if active else "Switched off"), "pillAmber" if waiting else ("pillGreen" if active else "pillGrey")))
            self.table.setCellWidget(r, 4, pill("set" if not p["no_pin"] else "not set", "pillBlue" if not p["no_pin"] else "pillAmber"))
            cell = QWidget()
            h = QHBoxLayout(cell)
            h.setContentsMargins(4, 2, 4, 2)
            if waiting:
                yes = QPushButton("Approve")
                yes.setObjectName("smallAction")
                yes.clicked.connect(lambda _=False, i=p["id"]: self._do(staff.decide_pending, i, True))
                no = QPushButton("Decline")
                no.setObjectName("smallAction")
                no.clicked.connect(lambda _=False, i=p["id"]: self._do(staff.decide_pending, i, False))
                h.addWidget(yes)
                h.addWidget(no)
            else:
                toggle = QPushButton("Switch off" if active else "Switch on")
                toggle.setObjectName("smallAction")
                toggle.clicked.connect(lambda _=False, i=p["id"], a=active: self._do(staff.set_active, i, not a))
                pin = QPushButton("Temporary password")
                pin.setObjectName("smallAction")
                pin.clicked.connect(lambda _=False, i=p["id"], n=p["name"]: self.temp_pin(i, n))
                h.addWidget(toggle)
                h.addWidget(pin)
            h.addStretch()
            self.table.setCellWidget(r, 5, cell)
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
        if not self.email.text().strip():
            self.message.setText("Type their email address: they sign in with it.")
            return
        try:
            uid = staff.add_staff(self.ctx.db, self.window.user["id"], self.name.text(), self.role.currentData(), self.email.text())
            pin = self.ctx.accounts.reset_password_for(self.window.user["id"], uid)
        except (ValueError, NotAllowed) as error:
            self.message.setText(str(error))
            return
        who = " ".join(self.name.text().split())
        self.name.clear()
        self.email.clear()
        self.message.setText("")
        self.window.data_changed()
        show_info(self, "Person added", f"Temporary password for {who}: {pin}\n\nTell them privately. They choose their own password the first time they sign in.")

    def temp_pin(self, person_id: str, name: str) -> None:
        try:
            pin = self.ctx.accounts.reset_password_for(self.window.user["id"], person_id)
        except (ValueError, NotAllowed) as error:
            self.message.setText(str(error))
            return
        show_info(self, "Temporary password", f"Temporary password for {name}: {pin}\n\nTell them privately. They choose a new password when they next sign in.")
        self.window.data_changed()
