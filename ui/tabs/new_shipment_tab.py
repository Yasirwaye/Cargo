from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFrame, QGridLayout, QHBoxLayout, QLineEdit, QListWidget, QPlainTextEdit, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

import config
from database.queries import customers, money, payments, rates, reference, shipments
from database.queries.permissions import NotAllowed
from ui import icons
from ui.box_widget import BoxWidget
from ui.dialogs.print_dialogs import PrintDialog
from ui.dialogs.saved_dialog import show_saved
from ui.styles.theme_engine import Palette
from ui.tabs.common import COUNTRIES
from ui.widgets import button, label, panel, row


class _OpenOnFocus(QObject):
    """Shows the rest of an address when the street field is clicked into."""

    def __init__(self, field: QLineEdit, reveal: QWidget):
        super().__init__(field)
        self.reveal = reveal
        field.installEventFilter(self)
        field.textChanged.connect(lambda text: reveal.setVisible(True) if text.strip() else None)

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.FocusIn:
            self.reveal.setVisible(True)
        return False


class AddressBlock(QWidget):
    """One side of a shipment: who, how to reach them, and where. Street address opens city, state and zip; an extra line (apartment, suite...) can be added and taken away."""

    def __init__(self, ship_to: bool = False):
        super().__init__()
        self.ship_to = ship_to
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self.name, self.company, self.email, self.phone = QLineEdit(), QLineEdit(), QLineEdit(), QLineEdit()
        for edit, hint in ((self.name, "Full name or company name"), (self.company, "Company name"), (self.email, "Email"), (self.phone, "Phone")):
            edit.setPlaceholderText(hint)
        layout.addLayout(row(self.name, self.company))
        layout.addLayout(row(self.email, self.phone))
        self.street = QLineEdit()
        self.street.setPlaceholderText("Street address")
        layout.addWidget(self.street)
        # the extra line: a plus to add it, a minus beside it to take it away
        self.apt_add = QPushButton("  Add apartment, suite, building, floor, etc.")
        self.apt_add.setObjectName("rowLink")
        self.apt_add.setCursor(Qt.CursorShape.PointingHandCursor)
        self.apt_add.setIcon(icons.icon("plus", Palette.ACCENT, 18))
        self.apt_add.clicked.connect(lambda: self.show_apartment(True))
        self.apt_row = QWidget()
        inner = QHBoxLayout(self.apt_row)
        inner.setContentsMargins(0, 0, 0, 0)
        self.apt_remove = QPushButton()
        self.apt_remove.setObjectName("rowLink")
        self.apt_remove.setIcon(icons.icon("minus", Palette.DANGER, 22))
        self.apt_remove.setToolTip("Remove this line")
        self.apt_remove.setCursor(Qt.CursorShape.PointingHandCursor)
        self.apt_remove.setFixedWidth(40)
        self.apt_remove.clicked.connect(lambda: self.show_apartment(False))
        self.apartment = QLineEdit()
        self.apartment.setPlaceholderText("Apartment, suite, building, floor, etc.")
        inner.addWidget(self.apt_remove)
        inner.addWidget(self.apartment, 1)
        self.apt_row.hide()
        if not ship_to:                                              # the extra address line belongs to Ship from only
            layout.addWidget(self.apt_add)
            layout.addWidget(self.apt_row)
        # shown when the street field is used
        self.more = QWidget()
        more = QVBoxLayout(self.more)
        more.setContentsMargins(0, 0, 0, 0)
        more.setSpacing(10)
        self.city, self.state, self.zip = QLineEdit(), QLineEdit(), QLineEdit()
        for edit, hint in ((self.city, "City"), (self.state, "State / region"), (self.zip, "Zip / postal code")):
            edit.setPlaceholderText(hint)
        more.addLayout(row(self.city, self.state, self.zip))
        self.country = None
        if ship_to:
            self.country = QComboBox()
            self.country.setEditable(True)
            self.country.addItems(COUNTRIES)
            self.country.setCurrentIndex(-1)
            self.country.lineEdit().setPlaceholderText("Country")
            more.addWidget(self.country)
        self.more.hide()
        layout.addWidget(self.more)
        self._opener = _OpenOnFocus(self.street, self.more)
        self.residential = QCheckBox("This is a residential address") if ship_to else None
        if self.residential:
            layout.addWidget(self.residential)

    def show_apartment(self, on: bool) -> None:
        if self.ship_to:
            return
        self.apt_row.setVisible(on)
        self.apt_add.setVisible(not on)
        if on:
            self.apartment.setFocus()
        else:
            self.apartment.clear()

    def values(self) -> dict:
        get = lambda e: e.text().strip()  # noqa: E731
        out = {"name": get(self.name), "company": get(self.company), "email": get(self.email), "phone": get(self.phone), "address": get(self.street), "apartment": get(self.apartment),
               "city": get(self.city), "state": get(self.state), "zip": get(self.zip)}
        if self.country is not None:
            out["country"] = self.country.currentText().strip()
            out["residential"] = "yes" if self.residential.isChecked() else ""
        return out

    def one_line(self) -> str:
        v = self.values()
        return ", ".join(x for x in (v["address"], v["apartment"], v["city"], v["state"], v["zip"]) if x)

    def clear(self) -> None:
        for edit in (self.name, self.company, self.email, self.phone, self.street, self.city, self.state, self.zip):
            edit.clear()
        self.show_apartment(False)
        self.more.hide()
        if self.country is not None:
            self.country.setCurrentIndex(-1)
            self.residential.setChecked(False)


class PackageEditor(QFrame):
    """One parcel: the box picture, and weight, length, width and height. Typing changes the box; so does right-clicking it."""
    changed = Signal()

    def __init__(self, number: int):
        super().__init__()
        self.setObjectName("panelInner")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.title = label(f"Package {number}", "caption")
        layout.addWidget(self.title)
        self.box = BoxWidget()
        layout.addWidget(self.box, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(label("Right-click the box to choose a size, or type the measurements.", "caption"), 0, Qt.AlignmentFlag.AlignHCenter)
        self.weight, self.length, self.width, self.height = (QDoubleSpinBox() for _ in range(4))
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(3)
        for n, (title, spin, unit, decimals) in enumerate((("Weight *", self.weight, " kg", 2), ("Length *", self.length, " cm", 1), ("Width *", self.width, " cm", 1), ("Height *", self.height, " cm", 1))):
            spin.setDecimals(decimals)
            spin.setSuffix(unit)
            spin.setRange(0, 5000)
            spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
            spin.setMinimumHeight(46)
            spin.valueChanged.connect(self._dims_changed)
            grid.addWidget(label(title, "caption"), 0, n)
            grid.addWidget(spin, 1, n)
        layout.addLayout(grid)
        self.categories = {}
        self.description = QComboBox()                                # the managers' list of goods, and you may also type your own words
        self.description.setEditable(True)
        self.description.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.description.lineEdit().setPlaceholderText("What is inside this package (optional)")
        self.description.currentTextChanged.connect(self._warn)
        self.fragile = QCheckBox("Fragile")
        self.warning = label("", "hint")
        self.warning.setWordWrap(True)
        layout.addLayout(row(self.description, self.fragile))
        layout.addWidget(self.warning)
        self.box.size_picked.connect(self.pick_size)

    def set_categories(self, categories: dict) -> None:
        keep = self.description.currentText()
        self.categories = categories
        self.description.blockSignals(True)
        self.description.clear()
        self.description.addItems(list(categories))
        self.description.setCurrentIndex(-1)
        self.description.setEditText(keep)
        self.description.blockSignals(False)
        self._warn(keep)

    def _warn(self, text: str) -> None:
        self.warning.setText(self.categories.get(text.strip(), ""))

    def pick_size(self, length: float, width: float, height: float) -> None:
        for spin, value in ((self.length, length), (self.width, width), (self.height, height)):
            spin.setValue(value)

    def _dims_changed(self) -> None:
        self.box.set_dims(self.length.value(), self.width.value(), self.height.value())
        self.changed.emit()

    def spec(self) -> dict:
        return {"weight_g": round(self.weight.value() * 1000), "length_mm": round(self.length.value() * 10), "width_mm": round(self.width.value() * 10), "height_mm": round(self.height.value() * 10),
                "description": self.description.currentText().strip(), "fragile": self.fragile.isChecked(), "packaging_type": ""}


class NewShipmentTab(QWidget):
    saved = Signal(str)

    def __init__(self, ctx, window):
        super().__init__()
        self.ctx, self.window = ctx, window
        self.customer_id = None
        self.categories = {}
        self.editors = []
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        page = QWidget()
        centre = QHBoxLayout(page)                                  # one calm column in the middle of the page
        centre.setContentsMargins(10, 14, 10, 14)
        column = QWidget()
        column.setMaximumWidth(900)
        column.setMinimumWidth(620)
        stack = QVBoxLayout(column)
        stack.setContentsMargins(0, 0, 0, 0)
        stack.setSpacing(16)
        centre.addStretch(1)
        centre.addWidget(column, 100)
        centre.addStretch(1)
        scroll.setWidget(page)
        outer.addWidget(scroll, 1)
        stack.addWidget(label("New shipment", "shop"))
        stack.addWidget(label("Nothing is sent anywhere until you press Save, and it works without internet.", "caption"))

        def step(number: int, title: str, hint: str = ""):
            frame, box = panel()
            box.setSpacing(12)
            header = QHBoxLayout()
            header.addWidget(label(str(number), "stepNumber"))
            header.addWidget(label(title, "step"))
            header.addStretch()
            box.addLayout(header)
            if hint:
                box.addWidget(label(hint, "caption"))
            stack.addWidget(frame)
            return frame, box

        # --- 1 ship from ---
        _, box = step(1, "Ship from")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Already a customer? Search by name or phone")
        self.search.textChanged.connect(self.find_customers)
        self.matches = QListWidget()
        self.matches.setMaximumHeight(96)
        self.matches.hide()                                          # shown only when the search finds someone
        self.matches.itemClicked.connect(self.pick_customer)
        self.chosen = label("", "caption")
        self.chosen.hide()
        self.sender = AddressBlock()
        self.sender.phone.textChanged.connect(self.warn_duplicate)
        self.sender.name.textEdited.connect(lambda _: self._forget_customer())
        self.duplicate = label("", "hint")
        self.duplicate.setWordWrap(True)
        for widget in (self.search, self.matches, self.chosen, self.sender, self.duplicate):
            box.addWidget(widget)

        # --- 2 ship to ---
        _, box = step(2, "Ship to")
        self.recipient = AddressBlock(ship_to=True)
        box.addWidget(self.recipient)

        # --- 3 packaging ---
        _, box = step(3, "Packaging", "Choose or type the size of each parcel. The billed weight is worked out for you.")
        self.package_layout = QVBoxLayout()
        self.package_layout.setSpacing(18)
        box.addLayout(self.package_layout)
        self.chargeable = label("", "caption")
        self.chargeable.setWordWrap(True)
        box.addWidget(self.chargeable)
        box.addLayout(row(button("+ Add another package", self.add_package, "secondary"), button("Remove last", self.remove_package, "quiet"), 1))
        self.add_package()

        # --- 4 what is inside ---
        self.categories = {}
        self.notes = QPlainTextEdit()
        self.notes.setPlaceholderText("Notes (optional)")
        self.notes.setMaximumHeight(64)
        self.booked = QCheckBox("The carrier is already booked: I have the tracking number")
        self.carrier = QComboBox()
        self.carrier.setEditable(True)
        self.carrier.lineEdit().setPlaceholderText("Carrier")
        self.tracking = QLineEdit()
        self.tracking.setPlaceholderText("Tracking number")
        self.carrier_box = QWidget()
        inner = QHBoxLayout(self.carrier_box)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.addWidget(self.carrier)
        inner.addWidget(self.tracking)
        self.carrier_box.hide()
        self.booked.toggled.connect(self.carrier_box.setVisible)
        self.carrier.currentTextChanged.connect(lambda text: self.booked.setChecked(True) if text.strip() else None)
        self.tracking.textChanged.connect(lambda text: self.booked.setChecked(True) if text.strip() else None)
        for widget in (self.notes, self.booked, self.carrier_box):
            box.addWidget(widget)

        # --- 5 price ---
        _, box = step(4, "Price", "Leave a line empty if it does not apply.")
        self.currency = QComboBox()
        for code in config.CURRENCIES:
            self.currency.addItem(code)
        self.currency.setCurrentText(config.DEFAULT_CURRENCY)
        self.currency.currentTextChanged.connect(self.refresh_total)
        self.charges = {kind: QLineEdit() for kind in ("freight", "packaging", "insurance", "discount")}
        box.addLayout(row(label("Currency", "caption"), self.currency, 1))
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(4)
        for n, (kind, edit) in enumerate(self.charges.items()):
            edit.setPlaceholderText("0.00")
            edit.textChanged.connect(self.refresh_total)
            grid.addWidget(label(kind.title() + (" (type it as a positive number)" if kind == "discount" else ""), "caption"), (n // 2) * 2, n % 2)
            grid.addWidget(edit, (n // 2) * 2 + 1, n % 2)
        box.addLayout(grid)

        # --- 6 payment ---
        _, box = step(5, "Payment")
        self.pay_now = QCheckBox("The customer pays now")
        self.pay_later = QCheckBox("Payment on delivery: the receiver pays when the parcel arrives")
        self.pay_amount = QLineEdit()
        self.pay_amount.setPlaceholderText("Amount received")
        self.pay_currency = QComboBox()
        for code in config.CURRENCIES:
            self.pay_currency.addItem(code)
        self.pay_method = QComboBox()
        self.pay_ref = QLineEdit()
        self.pay_ref.setPlaceholderText("Reference (M-Pesa code, ...)")
        self.pay_rate = QLineEdit(rates.current(ctx.db).get("rate", ctx.db.get_setting("last_usd_in_kes")))
        self.pay_rate.setPlaceholderText("Today's rate: KES for 1 USD (only when paying in the other currency)")
        self.rate_note = label(rates.describe(ctx.db), "caption")
        self.pay_box = QWidget()
        inner = QVBoxLayout(self.pay_box)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.setSpacing(10)
        inner.addLayout(row(self.pay_amount, self.pay_currency))
        for widget in (self.pay_method, self.pay_ref, self.pay_rate, self.rate_note):
            inner.addWidget(widget)
        self.pay_box.hide()
        self.pay_now.toggled.connect(self.pay_box.setVisible)
        self.pay_amount.textChanged.connect(lambda text: self.pay_now.setChecked(True) if text.strip() else None)
        self.pay_now.toggled.connect(lambda on: self.pay_later.setChecked(False) if on else None)          # one plan at a time
        self.pay_later.toggled.connect(lambda on: self.pay_now.setChecked(False) if on else None)
        self.pay_later.toggled.connect(lambda on: self.pay_amount.clear() if on else None)
        box.addWidget(self.pay_now)
        box.addWidget(self.pay_box)
        box.addWidget(self.pay_later)
        box.addWidget(label("With payment on delivery nothing is collected now: the amount stays owed (you will see it under Balances) until it is paid.", "caption"))
        stack.addStretch(1)

        # --- the bar at the bottom: the total and the one button that matters ---
        bar = QFrame()
        bar.setObjectName("panel")
        bar_layout = QHBoxLayout(bar)
        bar_layout.setContentsMargins(18, 10, 18, 10)
        self.total = label("", "total")
        self.message = label("", "hint")
        self.message.setWordWrap(True)
        bar_layout.addWidget(self.total)
        bar_layout.addWidget(self.message, 1)
        bar_layout.addWidget(button("Clear", self.clear, "quiet"))
        bar_layout.addWidget(button("Save shipment", self.save, "primary"))
        outer.addWidget(bar)
        self.load_lists()
        self.refresh_total()

    # ---- customer --------------------------------------------------------------------------------------------
    def find_customers(self, text: str) -> None:
        self.matches.clear()
        if text.strip():
            for c in customers.search(self.ctx.db, text, 8):
                self.matches.addItem(f"{c['name']}   {c['phone'] or ''}")
                self.matches.item(self.matches.count() - 1).setData(256, c["id"])
        self.matches.setVisible(self.matches.count() > 0)

    def pick_customer(self, item) -> None:
        self.customer_id = item.data(256)
        found = next((c for c in customers.search(self.ctx.db, item.text().split("   ")[0], 20) if c["id"] == self.customer_id), None)
        self.chosen.show()
        self.chosen.setText(f"Using the saved customer: {item.text().strip()}. Type in the name to make a new one instead.")
        self.sender.clear()
        self.sender.name.setText(item.text().split("   ")[0].strip())
        if found:
            self.sender.phone.setText(found["phone"] or "")
            if found.get("residence"):
                self.sender.street.setText(found["residence"])
        self.matches.hide()

    def _forget_customer(self) -> None:
        if self.customer_id:
            self.customer_id = None
            self.chosen.setText("")
            self.chosen.hide()

    def warn_duplicate(self, text: str) -> None:
        found = customers.find_by_phone(self.ctx.db, text) if len(text) >= 6 and not self.customer_id else []
        self.duplicate.setText("This number already belongs to: " + ", ".join(c["name"] for c in found) + ". Search for them above instead of making a second record." if found else "")

    # ---- packages and totals ---------------------------------------------------------------------------------
    def add_package(self) -> None:
        editor = PackageEditor(len(self.editors) + 1)
        editor.set_categories(self.categories)
        editor.changed.connect(self.refresh_weights)
        self.editors.append(editor)
        self.package_layout.addWidget(editor)
        self.refresh_weights()

    def remove_package(self) -> None:
        if len(self.editors) > 1:
            editor = self.editors.pop()
            self.package_layout.removeWidget(editor)
            editor.hide()
            editor.setParent(None)
            editor.deleteLater()
            self.refresh_weights()

    def package_specs(self) -> list:
        return [e.spec() for e in self.editors]

    def refresh_weights(self) -> None:
        parts = [f"package {i}: {shipments.chargeable_weight_g(p) / 1000:g} kg" for i, p in enumerate(self.package_specs(), start=1)]
        self.chargeable.setText("Billed weight (the larger of real and volume weight)  " + "   ".join(parts))

    def charge_specs(self) -> list:
        out = []
        for kind, edit in self.charges.items():
            if edit.text().strip():
                amount = money.to_minor(edit.text())
                if amount:
                    out.append({"kind": kind, "amount_minor": -amount if kind == "discount" else amount})
        return out

    def refresh_total(self) -> None:
        try:
            total = sum(c["amount_minor"] for c in self.charge_specs())
            self.total.setText("Total " + money.format_money(total, self.currency.currentText()))
        except ValueError:
            self.total.setText("Total -")
        if not self.pay_currency.hasFocus():
            self.pay_currency.setCurrentText(self.currency.currentText())

    def load_lists(self) -> None:
        """Carriers, categories and payment methods are the managers' editable lists (kept as they are when the page is refreshed)."""
        self.categories = reference.categories(self.ctx.db)
        for editor in self.editors:
            editor.set_categories(self.categories)
        for box, entries in ((self.carrier, [(n, n) for n in reference.carriers(self.ctx.db)]), (self.pay_method, [(n, c) for c, n in reference.payment_methods(self.ctx.db).items()])):
            keep_text, keep_data = box.currentText(), box.currentData()
            box.blockSignals(True)
            box.clear()
            for text, data in entries:
                box.addItem(text, data)
            index = box.findData(keep_data) if keep_data is not None else box.findText(keep_text)
            box.setCurrentIndex(index if index >= 0 else (0 if box is self.pay_method else -1))       # the carrier starts unchosen, with a hint showing
            if index < 0 and box is self.carrier:
                box.setEditText("")
            box.blockSignals(False)

    def contents_category(self) -> str:
        """The goods category of the shipment: what the first package says, when it is one of the managers' list."""
        text = self.editors[0].description.currentText().strip()
        return text if text in self.categories else ""

    # ---- saving ----------------------------------------------------------------------------------------------
    def save(self) -> bool:
        user = self.window.user
        if self.window.read_only:
            self.message.setText("This computer is read only until the payment is made.")
            return False
        try:
            if not self.customer_id and not self.sender.values()["name"]:
                raise ValueError("Ship from: type the name of the customer who is sending this (full name or company name), or search for an existing customer.")
            recipient = self.recipient.values()
            specs, charge_specs = self.package_specs(), self.charge_specs()
            shipments.check_new(recipient, specs, charge_specs, self.currency.currentText())        # nothing is created until everything is known to be valid
            pay_minor = 0
            if self.pay_amount.text().strip():
                pay_minor = money.to_minor(self.pay_amount.text())
                if pay_minor <= 0:
                    raise ValueError("The amount received must be above zero.")
                if self.pay_currency.currentText() != self.currency.currentText() and not self.pay_rate.text().strip():
                    raise ValueError("The customer is paying in a different currency. Enter today's USD to KES rate (under Payment).")
            customer_id = self.customer_id
            if not customer_id:
                s = self.sender.values()
                if not s["name"]:
                    raise ValueError("Ship from: type the name of the customer who is sending this (full name or company name), or search for an existing customer.")
                customer_id = customers.create_customer(self.ctx.db, user["id"], s["name"], s["phone"], s["email"], self.sender.one_line(), f"Company: {s['company']}" if s["company"] else "")
            made = shipments.create_shipment(self.ctx.db, user["id"], customer_id, recipient, specs, charge_specs, self.currency.currentText(), year=self.ctx.year(),
                                             contents_category=self.contents_category(), notes=("Payment on delivery. " if self.pay_later.isChecked() else "") + self.notes.toPlainText(), carrier=self.carrier.currentText().strip(),
                                             tracking_no=self.tracking.text().strip())
            receipt, payment_problem = "", ""
            if pay_minor:
                try:
                    pay_currency = self.pay_currency.currentText()
                    other = pay_currency != self.currency.currentText()
                    result = payments.record_payment(self.ctx.db, user["id"], made["id"], pay_minor, pay_currency, self.pay_method.currentData(), self.pay_ref.text(),
                                                     year=self.ctx.year(), usd_in_kes=self.pay_rate.text().strip() if other else None)
                    receipt = f"\nReceipt {result['receipt_no']}"
                    if other:
                        self.ctx.db.set_setting("last_usd_in_kes", self.pay_rate.text().strip())
                except (ValueError, NotAllowed) as error:               # the shipment exists now: never make it twice
                    payment_problem = f"\n\nThe payment was NOT recorded: {error}\nOpen the shipment under Shipments and press Add payment."
        except (ValueError, NotAllowed) as error:
            self.message.setText(str(error))
            return False
        self.message.setText("")
        self.last_saved = made
        self.window.data_changed()
        # the form stays filled until the person presses Print or Close; only then does it start a new shipment
        show_saved(self, "Shipment saved", f"Reference {made['ref']}{receipt}{payment_problem}\n\nIt is saved on this computer and will reach the others within a minute.\nPrint the A4 page (consignment note) now?",
                   lambda: self.print_a4(made["id"]))
        self.clear()
        self.saved.emit(made["id"])
        return True

    def print_a4(self, shipment_id: str) -> None:
        dialog = PrintDialog(self.ctx, self.window.user, "consignment_note", shipment_id, parent=self)
        if dialog.exec():
            self.window.data_changed()

    def clear(self) -> None:
        self.customer_id = None
        for edit in (self.search, self.tracking, self.pay_amount, self.pay_ref, *self.charges.values()):
            edit.clear()
        self.sender.clear()
        self.recipient.clear()
        self.matches.clear()
        self.matches.hide()
        self.chosen.setText("")
        self.chosen.hide()
        self.carrier.setCurrentIndex(-1)
        self.carrier.setEditText("")
        self.notes.clear()
        while len(self.editors) > 1:
            self.remove_package()
        only = self.editors[0]
        for spin in (only.weight, only.length, only.width, only.height):
            spin.setValue(0)
        only.description.setEditText("")
        only.fragile.setChecked(False)
        self.currency.setCurrentText(config.DEFAULT_CURRENCY)
        self.booked.setChecked(False)                      # the optional parts fold away again
        self.pay_now.setChecked(False)
        self.pay_later.setChecked(False)
        self.refresh_total()
        self.refresh_weights()

    def refresh(self) -> None:
        self.load_lists()
        current = rates.current(self.ctx.db)
        self.rate_note.setText(rates.describe(self.ctx.db))
        if current and not self.pay_rate.hasFocus():
            self.pay_rate.setText(current["rate"])
