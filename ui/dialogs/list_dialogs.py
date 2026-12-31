"""The managers' list editor and the currency-swap record."""
from decimal import Decimal

from PySide6.QtWidgets import QComboBox, QLineEdit

import config
from database.queries import money, payments, reference
from ui.dialogs.shipment_dialogs import _Dialog
from ui.tabs.common import fill_table, make_table, selected_id
from ui.widgets import button, label, row


class ListsDialog(_Dialog):
    """Carriers, content categories, payment methods and packaging types. Items are hidden, never deleted, so old shipments still show them."""

    def __init__(self, ctx, user, parent=None):
        super().__init__("Edit the lists", parent, width=520)
        self.ctx, self.user = ctx, user
        self.which = QComboBox()
        for key, name in reference.LISTS.items():
            self.which.addItem(name, key)
        self.which.currentIndexChanged.connect(self.show_items)
        self.table = make_table(["Name", "Note shown to staff", "Shown?"], [170, 230, 70])
        self.name = QLineEdit()
        self.name.setPlaceholderText("A new name, for example TNT")
        self.note = QLineEdit()
        self.note.setPlaceholderText("Note or warning (optional)")
        self.layout_.addWidget(self.which)
        self.layout_.addWidget(self.table)
        self.layout_.addLayout(row(button("Hide / show the selected one", self.toggle, "quiet"), 1))
        self.layout_.addWidget(self.name)
        self.layout_.addWidget(self.note)
        self.layout_.addLayout(row(button("Add to the list", self.add, "secondary"), 1))
        note = label("A hidden item is no longer offered, but shipments that already use it keep showing it. Changes reach every computer within a minute.", "caption")
        note.setWordWrap(True)
        self.layout_.addWidget(note)
        self.table.setMinimumHeight(230)
        self.layout_.addWidget(self.message)
        self.layout_.addLayout(row(button("Done", self.accept, "primary")))
        self.show_items()

    def current_list(self) -> str:
        return self.which.currentData()

    def show_items(self) -> None:
        self.items = reference.items(self.ctx.db, self.current_list(), include_hidden=True)
        fill_table(self.table, [[i["name"], i["note"], "Yes" if i["active"] else "Hidden"] for i in self.items], ids=[i["code"] for i in self.items])

    def add(self) -> None:
        try:
            reference.add_item(self.ctx.db, self.user["id"], self.current_list(), self.name.text(), self.note.text())
        except (ValueError, Exception) as error:  # noqa: BLE001  (NotAllowed and ValueError both carry a message for staff)
            self.message.setText(str(error))
            return
        self.name.clear()
        self.note.clear()
        self.message.setText("")
        self.show_items()

    def toggle(self) -> None:
        code = selected_id(self.table)
        item = next((i for i in self.items if i["code"] == code), None)
        if not item:
            self.message.setText("Select an item in the table first.")
            return
        try:
            reference.set_active(self.ctx.db, self.user["id"], self.current_list(), code, not item["active"])
        except Exception as error:  # noqa: BLE001
            self.message.setText(str(error))
            return
        self.message.setText("")
        self.show_items()


class SwapDialog(_Dialog):
    """Cash swapped between the two currencies outside any shipment. The rate is worked out from the two amounts and written down with it."""

    def __init__(self, ctx, user, parent=None):
        super().__init__("Record a currency swap", parent)
        self.ctx, self.user = ctx, user
        self.got_amount, self.got_currency = QLineEdit(), QComboBox()
        self.gave_amount, self.gave_currency = QLineEdit(), QComboBox()
        for box in (self.got_currency, self.gave_currency):
            for code in config.CURRENCIES:
                box.addItem(code)
        self.got_currency.setCurrentText("USD")
        self.gave_currency.setCurrentText("KES")
        self.got_amount.setPlaceholderText("Cash we received")
        self.gave_amount.setPlaceholderText("Cash we paid out")
        self.note = QLineEdit()
        self.note.setPlaceholderText("Why? For example: till needed shillings")
        self.rate_text = label("", "caption")
        for widget in (self.got_amount, self.got_currency, self.gave_amount, self.gave_currency):
            widget.textChanged.connect(self.show_rate) if isinstance(widget, QLineEdit) else widget.currentTextChanged.connect(self.show_rate)
        self.layout_.addWidget(label("Cash received", "caption"))
        self.layout_.addLayout(row(self.got_amount, self.got_currency))
        self.layout_.addWidget(label("Cash paid out", "caption"))
        self.layout_.addLayout(row(self.gave_amount, self.gave_currency))
        self.layout_.addWidget(self.rate_text)
        self.layout_.addWidget(self.note)
        self.finish("Save swap")

    def show_rate(self) -> None:
        try:
            got, gave = money.to_minor(self.got_amount.text()), money.to_minor(self.gave_amount.text())
            usd, kes = (got, gave) if self.got_currency.currentText() == "USD" else (gave, got)
            self.rate_text.setText(f"That is USD 1 = KES {(Decimal(kes) / Decimal(usd)).quantize(Decimal('0.01'))}" if usd and kes else "")
        except (ValueError, ArithmeticError):
            self.rate_text.setText("")

    def run(self) -> None:
        payments.record_swap(self.ctx.db, self.user["id"], self.got_currency.currentText(), money.to_minor(self.got_amount.text()),
                             self.gave_currency.currentText(), money.to_minor(self.gave_amount.text()), self.note.text())
