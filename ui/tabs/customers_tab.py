from PySide6.QtWidgets import QLineEdit, QWidget

from database.queries import customers, shipments
from database.queries.permissions import NotAllowed
from ui.styles.theme_engine import show_error
from ui.tabs.common import STATUS_NAMES, fill_table, fit_height, make_table, money, selected_id, when
from ui.widgets import button, label, page_layout, panel, row


class CustomersTab(QWidget):
    def __init__(self, ctx, window):
        super().__init__()
        self.ctx, self.window, self.current = ctx, window, None
        layout = page_layout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search by name or phone")
        self.search.textChanged.connect(self.refresh)
        layout.addWidget(self.search)
        self.table = make_table(["Name", "Phone", "Area"], [260, 160, 200])
        self.table.itemSelectionChanged.connect(self.show_selected)
        layout.addWidget(self.table, 2)
        frame, box = panel("Customer")
        self.name, self.phone, self.residence = QLineEdit(), QLineEdit(), QLineEdit()
        for edit, hint in ((self.name, "Name"), (self.phone, "Phone"), (self.residence, "Area / residence")):
            edit.setPlaceholderText(hint)
            box.addWidget(edit)
        self.message = label("", "hint")
        box.addWidget(self.message)
        box.addLayout(row(button("Save", self.save, "primary"), button("New customer", self.new, "quiet"), 1))
        self.history = make_table(["Reference", "Status", "Currency", "Balance", "Date"], [190, 110, 80, 120, 120])
        box.addWidget(self.history)
        layout.addWidget(frame, 2)

    def refresh(self) -> None:
        rows = customers.search(self.ctx.db, self.search.text(), 200)
        fill_table(self.table, [[c["name"], c["phone"] or "", c["residence"]] for c in rows], ids=[c["id"] for c in rows])

    def show_selected(self) -> None:
        cid = selected_id(self.table)
        if not cid:
            return
        self.current = cid
        with self.ctx.db.get_db() as conn:
            c = conn.execute("SELECT * FROM customers WHERE id = ?", (cid,)).fetchone()
        self.name.setText(c["name"])
        self.phone.setText(c["phone"] or "")
        self.residence.setText(c["residence"])
        mine = [s for s in shipments.list_shipments(self.ctx.db, limit=2000) if s["customer"] == c["name"]]
        fill_table(self.history, [[s["ref"], STATUS_NAMES.get(s["status"], s["status"]), s["currency"], money(s["balance"], s["currency"]), when(s["created_at"])[:11]] for s in mine], right_aligned=(3,))
        self.history.setMaximumHeight(34 * 6 + 40)

    def new(self) -> None:
        self.current = None
        for edit in (self.name, self.phone, self.residence):
            edit.clear()
        self.message.setText("")

    def save(self) -> bool:
        try:
            if self.current:
                customers.update_customer(self.ctx.db, self.window.user["id"], self.current, name=self.name.text(), phone=self.phone.text(), residence=self.residence.text())
            else:
                same = customers.find_by_phone(self.ctx.db, self.phone.text())
                if same:
                    raise ValueError(f"This number already belongs to {same[0]['name']}. Select them in the list instead.")
                self.current = customers.create_customer(self.ctx.db, self.window.user["id"], self.name.text(), self.phone.text(), residence=self.residence.text())
        except (ValueError, NotAllowed) as error:
            self.message.setText(str(error))
            return False
        self.message.setText("Saved.")
        self.window.data_changed()
        return True
