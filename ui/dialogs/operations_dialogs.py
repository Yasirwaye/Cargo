from datetime import date, datetime, timedelta, timezone

from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QLineEdit, QPlainTextEdit

from database.queries import operations, reference, shipments
from sync.engine import RULES
from ui.dialogs.shipment_dialogs import _Dialog
from ui.tabs.common import STATUS_NAMES, make_table
from ui.widgets import button, label, row


class PackDialog(_Dialog):
    """Weigh and pack: the warehouse types the REAL weight and size of every package, then the shipment becomes Packed."""

    def __init__(self, ctx, user, shipment: dict, parent=None):
        super().__init__(f"Weigh and pack {shipment['ref']}", parent, width=640)
        self.ctx, self.user, self.shipment = ctx, user, shipment
        self.layout_.addWidget(label("Put each package on the scale and measure it. What you enter replaces what was written at the counter.", "caption"))
        self.table = make_table(["Package", "Weight", "Length", "Width", "Height", "Packaging"], [90, 90, 90, 90, 90, 140])
        packages = [p for p in shipment["packages"] if not p["voided_at"]]
        self.packages = packages
        self.table.setRowCount(len(packages))
        self.types = reference.packaging_types(ctx.db)
        for r, p in enumerate(packages):
            self.table.setItem(r, 0, self._item(p["package_ref"][-6:]))
            for c, (key, scale) in enumerate((("weight_g", 1000), ("length_mm", 10), ("width_mm", 10), ("height_mm", 10)), start=1):
                box = QDoubleSpinBox()
                box.setDecimals(2 if key == "weight_g" else 1)
                box.setSuffix(" kg" if key == "weight_g" else " cm")
                box.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)          # plain boxes with the unit inside, the same as the New Shipment page
                box.setRange(0, 5000)
                box.setValue(p[key] / scale)
                box.selectAll()
                self.table.setCellWidget(r, c, box)
            combo = QComboBox()
            combo.addItems([""] + self.types)
            combo.setCurrentText(p["packaging_type"])
            self.table.setCellWidget(r, 5, combo)
            self.table.setRowHeight(r, 56)                                           # room for the boxes: they no longer overlap the row above
        self.table.setMinimumHeight(60 + 60 * len(packages))
        self.notes = QPlainTextEdit(shipment["packaging_notes"])
        self.notes.setPlaceholderText("Packaging notes (for example: wrapped in bubble wrap)")
        self.notes.setMaximumHeight(60)
        self.layout_.addWidget(self.table)
        self.layout_.addWidget(self.notes)
        self.finish("Mark as packed")

    @staticmethod
    def _item(text):
        from PySide6.QtWidgets import QTableWidgetItem
        return QTableWidgetItem(text)

    def run(self) -> None:
        specs = []
        for r, p in enumerate(self.packages):
            value = lambda c: self.table.cellWidget(r, c).value()  # noqa: E731
            specs.append({"id": p["id"], "weight_g": round(value(1) * 1000), "length_mm": round(value(2) * 10), "width_mm": round(value(3) * 10), "height_mm": round(value(4) * 10),
                          "packaging_type": self.table.cellWidget(r, 5).currentText()})
        operations.pack(self.ctx.db, self.user["id"], self.shipment["id"], specs, self.notes.toPlainText().strip())


class StepDialog(_Dialog):
    """A status step that needs a reason (hold, problem, cancel, returned, lost) or a tracking update."""

    def __init__(self, ctx, user, shipment: dict, choices: list, title: str = "Record a step", parent=None):
        super().__init__(f"{title}: {shipment['ref']}", parent)
        self.ctx, self.user, self.shipment = ctx, user, shipment
        self.status = QComboBox()
        for s in choices:
            self.status.addItem(STATUS_NAMES.get(s, s), s)
        self.note = QLineEdit()
        self.layout_.addWidget(self.status)
        self.layout_.addWidget(self.note)
        self.status.currentIndexChanged.connect(self._hint)
        self._hint()
        self.finish("Save")

    def _hint(self) -> None:
        needs = self.status.currentData() in RULES["reason_required"]
        self.note.setPlaceholderText("Reason (required)" if needs else "Note, for example the carrier's tracking update (optional)")

    def run(self) -> None:
        shipments.add_event(self.ctx.db, self.user["id"], self.shipment["id"], self.status.currentData(), self.note.text())


class DeliveryDialog(_Dialog):
    def __init__(self, ctx, user, shipment: dict, parent=None):
        super().__init__(f"Confirm delivery: {shipment['ref']}", parent)
        self.ctx, self.user, self.shipment = ctx, user, shipment
        self.receiver = QLineEdit()
        self.receiver.setPlaceholderText("Who received it? (name)")
        self.day = QLineEdit((datetime.now(timezone.utc) + timedelta(hours=3)).strftime("%Y-%m-%d"))
        self.note = QLineEdit()
        self.note.setPlaceholderText("Note, for example how the delivery was confirmed (optional)")
        self.photo = ""                                     # a test can set this to skip the file chooser
        self.photo_label = label("No photo chosen (optional)", "caption")
        self.layout_.addWidget(self.receiver)
        self.layout_.addLayout(row(label("Delivered on (YYYY-MM-DD)", "caption"), self.day))
        self.layout_.addWidget(self.note)
        self.layout_.addLayout(row(button("Attach a photo or screenshot of the delivery...", self.choose_photo, "quiet"), self.photo_label, 1))
        self.finish("Confirm delivery")

    def choose_photo(self) -> None:
        from ui.dialogs.attachment_dialogs import choose_file
        chosen = choose_file(self)
        if chosen:
            self.photo = chosen
            self.photo_label.setText(chosen.replace("\\", "/").rsplit("/", 1)[-1])

    def run(self) -> None:
        from database.queries import attachments
        prepared = attachments.prepare(self.photo) if self.photo else None            # checked first, so a bad file cannot leave a delivery half recorded
        operations.confirm_delivery(self.ctx.db, self.user["id"], self.shipment["id"], self.receiver.text(), self.day.text().strip(), self.note.text())
        if prepared:
            attachments.add(self.ctx.db, self.user["id"], self.shipment["id"], prepared, "delivery_photo", "Delivery confirmation")
