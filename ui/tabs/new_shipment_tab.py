from PySide6.QtCore import Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QDoubleSpinBox, QGridLayout, QLineEdit, QListWidget, QPlainTextEdit, QScrollArea, QTableWidget, QWidget

import config
from database.queries import customers, money, payments, rates, reference, shipments
from database.queries.permissions import NotAllowed
from ui.styles.theme_engine import show_info
from ui.tabs.common import COUNTRIES
from ui.widgets import button, label, page_layout, panel, row


class NewShipmentTab(QWidget):
    saved = Signal(str)

    def __init__(self, ctx, window):
        super().__init__()
        self.ctx, self.window = ctx, window
        self.customer_id = None
        outer = page_layout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        body = QWidget()
        grid = QGridLayout(body)
        grid.setSpacing(12)
        scroll.setWidget(body)
        outer.addWidget(scroll)

        # --- who is sending ---
        frame, box = panel("1. Sender (the customer)")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search by name or phone")
        self.search.textChanged.connect(self.find_customers)
        self.matches = QListWidget()
        self.matches.setMaximumHeight(90)
        self.matches.itemClicked.connect(self.pick_customer)
        self.chosen = label("No customer chosen", "caption")
        self.new_name, self.new_phone = QLineEdit(), QLineEdit()
        self.new_name.setPlaceholderText("or a new customer: name")
        self.new_phone.setPlaceholderText("phone")
        self.new_phone.textChanged.connect(self.warn_duplicate)
        self.duplicate = label("", "hint")
        self.duplicate.setWordWrap(True)
        for widget in (self.search, self.matches, self.chosen, self.new_name, self.new_phone, self.duplicate):
            box.addWidget(widget)
        grid.addWidget(frame, 0, 0)

        # --- recipient ---
        frame, box = panel("2. Recipient")
        self.r_name, self.r_phone, self.r_address, self.r_city = QLineEdit(), QLineEdit(), QLineEdit(), QLineEdit()
        for edit, hint in ((self.r_name, "Name"), (self.r_phone, "Phone"), (self.r_address, "Address"), (self.r_city, "City")):
            edit.setPlaceholderText(hint)
            box.addWidget(edit)
        self.r_country = QComboBox()
        self.r_country.setEditable(True)
        self.r_country.addItems(COUNTRIES)
        self.r_country.setCurrentIndex(-1)
        self.r_country.lineEdit().setPlaceholderText("Country")
        box.addWidget(self.r_country)
        grid.addWidget(frame, 0, 1)

        # --- packages ---
        frame, box = panel("3. Packages")
        self.packages = QTableWidget(0, 6)
        self.packages.setHorizontalHeaderLabels(["Weight (kg)", "Length (cm)", "Width (cm)", "Height (cm)", "What is inside", "Fragile"])
        self.packages.verticalHeader().hide()
        self.packages.setMinimumHeight(150)
        self.packages.horizontalHeader().setStretchLastSection(False)
        self.packages.setColumnWidth(4, 220)
        box.addWidget(self.packages)
        self.chargeable = label("", "caption")
        box.addWidget(self.chargeable)
        box.addLayout(row(button("Add package", self.add_package, "secondary"), button("Remove last", self.remove_package, "quiet"), 1))
        grid.addWidget(frame, 1, 0, 1, 2)
        self.add_package()

        # --- contents and carrier ---
        frame, box = panel("4. Contents and carrier")
        self.categories = {}
        self.category = QComboBox()
        self.category.currentTextChanged.connect(self.category_warning)
        self.warning = label("", "hint")
        self.warning.setWordWrap(True)
        self.carrier = QComboBox()
        self.carrier.setEditable(True)
        self.tracking = QLineEdit()
        self.tracking.setPlaceholderText("Tracking number (when booked)")
        self.notes = QPlainTextEdit()
        self.notes.setPlaceholderText("Notes")
        self.notes.setMaximumHeight(60)
        for widget in (self.category, self.warning, label("Carrier (leave empty until it is booked on the carrier's website)", "caption"), self.carrier, self.tracking, self.notes):
            box.addWidget(widget)
        grid.addWidget(frame, 2, 0)

        # --- charges ---
        frame, box = panel("5. Charges")
        self.currency = QComboBox()
        for code in config.CURRENCIES:
            self.currency.addItem(code)
        self.currency.setCurrentText(config.DEFAULT_CURRENCY)
        self.currency.currentTextChanged.connect(self.refresh_total)
        self.charges = {kind: QLineEdit() for kind in ("freight", "packaging", "insurance", "discount")}
        box.addLayout(row(label("Currency", "caption"), self.currency, 1))
        for kind, edit in self.charges.items():
            edit.setPlaceholderText("0.00")
            edit.textChanged.connect(self.refresh_total)
            box.addLayout(row(label(kind.title() + (" (enter as a positive number)" if kind == "discount" else ""), "caption"), edit))
        self.total = label("", "total")
        box.addWidget(self.total)
        grid.addWidget(frame, 2, 1)

        # --- payment now ---
        frame, box = panel("6. Payment now (optional)")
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
        box.addLayout(row(self.pay_amount, self.pay_currency))
        for widget in (self.pay_method, self.pay_ref, self.pay_rate, self.rate_note):
            box.addWidget(widget)
        grid.addWidget(frame, 3, 0, 1, 2)

        self.message = label("", "hint")
        self.message.setWordWrap(True)
        outer.addWidget(self.message)
        outer.addLayout(row(button("Save shipment", self.save, "primary"), button("Clear", self.clear, "quiet"), 1))
        self.load_lists()
        self.refresh_total()

    # ---- customer --------------------------------------------------------------------------------------------
    def find_customers(self, text: str) -> None:
        self.matches.clear()
        if text.strip():
            for c in customers.search(self.ctx.db, text, 8):
                item = self.matches.addItem(f"{c['name']}   {c['phone'] or ''}")
                self.matches.item(self.matches.count() - 1).setData(256, c["id"])

    def pick_customer(self, item) -> None:
        self.customer_id = item.data(256)
        self.chosen.setText(f"Sender: {item.text().strip()}")
        self.new_name.clear()
        self.new_phone.clear()

    def warn_duplicate(self, text: str) -> None:
        found = customers.find_by_phone(self.ctx.db, text) if len(text) >= 6 else []
        self.duplicate.setText("This number already belongs to: " + ", ".join(c["name"] for c in found) + ". Choose them above instead of making a second record." if found else "")

    # ---- packages and totals ---------------------------------------------------------------------------------
    def add_package(self) -> None:
        r = self.packages.rowCount()
        self.packages.insertRow(r)
        for c in range(4):
            box = QDoubleSpinBox()
            box.setDecimals(2 if c == 0 else 1)
            box.setRange(0, 5000)
            box.valueChanged.connect(self.refresh_weights)
            self.packages.setCellWidget(r, c, box)
        self.packages.setCellWidget(r, 4, QLineEdit())
        self.packages.setCellWidget(r, 5, QCheckBox())

    def remove_package(self) -> None:
        if self.packages.rowCount() > 1:
            self.packages.removeRow(self.packages.rowCount() - 1)
            self.refresh_weights()

    def package_specs(self) -> list:
        specs = []
        for r in range(self.packages.rowCount()):
            get = lambda c: self.packages.cellWidget(r, c)  # noqa: E731
            specs.append({"weight_g": round(get(0).value() * 1000), "length_mm": round(get(1).value() * 10), "width_mm": round(get(2).value() * 10), "height_mm": round(get(3).value() * 10),
                          "description": get(4).text(), "fragile": get(5).isChecked(), "packaging_type": ""})
        return specs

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

    def category_warning(self, name: str) -> None:
        self.warning.setText(self.categories.get(name, ""))

    def load_lists(self) -> None:
        """Carriers, categories and payment methods are the managers' editable lists (kept as they are when the page is refreshed)."""
        self.categories = reference.categories(self.ctx.db)
        for box, entries in ((self.category, [("", None)] + [(n, n) for n in self.categories]), (self.carrier, [("", None)] + [(n, n) for n in reference.carriers(self.ctx.db)]),
                             (self.pay_method, [(n, c) for c, n in reference.payment_methods(self.ctx.db).items()])):
            keep_text, keep_data = box.currentText(), box.currentData()
            box.blockSignals(True)
            box.clear()
            for text, data in entries:
                box.addItem(text, data)
            index = box.findData(keep_data) if keep_data is not None else box.findText(keep_text)
            box.setCurrentIndex(index if index >= 0 else 0)
            box.blockSignals(False)
        self.category_warning(self.category.currentText())

    # ---- saving ----------------------------------------------------------------------------------------------
    def save(self) -> bool:
        user = self.window.user
        if self.window.read_only:
            self.message.setText("This computer is read only until the payment is made.")
            return False
        try:
            customer_id = self.customer_id
            if not customer_id:
                if not self.new_name.text().strip():
                    raise ValueError("Choose the customer who is sending this, or type a new customer's name.")
                customer_id = customers.create_customer(self.ctx.db, user["id"], self.new_name.text(), self.new_phone.text())
            recipient = {"name": self.r_name.text(), "phone": self.r_phone.text(), "address": self.r_address.text(), "city": self.r_city.text(), "country": self.r_country.currentText()}
            made = shipments.create_shipment(self.ctx.db, user["id"], customer_id, recipient, self.package_specs(), self.charge_specs(), self.currency.currentText(), year=self.ctx.year(),
                                             contents_category=self.category.currentText(), notes=self.notes.toPlainText(), carrier=self.carrier.currentText().strip(),
                                             tracking_no=self.tracking.text().strip())
            receipt = ""
            if self.pay_amount.text().strip():
                pay_currency = self.pay_currency.currentText()
                other = pay_currency != self.currency.currentText()
                result = payments.record_payment(self.ctx.db, user["id"], made["id"], money.to_minor(self.pay_amount.text()), pay_currency, self.pay_method.currentData(), self.pay_ref.text(),
                                                 year=self.ctx.year(), usd_in_kes=self.pay_rate.text().strip() if other else None)
                receipt = f"\nReceipt {result['receipt_no']}"
                if other:
                    self.ctx.db.set_setting("last_usd_in_kes", self.pay_rate.text().strip())
        except (ValueError, NotAllowed) as error:
            self.message.setText(str(error))
            return False
        self.message.setText("")
        self.last_saved = made
        self.clear()
        self.saved.emit(made["id"])
        self.window.data_changed()
        show_info(self, "Shipment saved", f"Reference {made['ref']}{receipt}\n\nIt is saved on this computer and will reach the others within a minute.")
        return True

    def clear(self) -> None:
        self.customer_id = None
        for edit in (self.search, self.new_name, self.new_phone, self.r_name, self.r_phone, self.r_address, self.r_city, self.tracking, self.pay_amount, self.pay_ref, *self.charges.values()):
            edit.clear()
        self.matches.clear()
        self.chosen.setText("No customer chosen")
        self.r_country.setCurrentIndex(-1)
        self.category.setCurrentIndex(0)
        self.carrier.setCurrentIndex(0)
        self.notes.clear()
        self.packages.setRowCount(0)
        self.add_package()
        self.currency.setCurrentText(config.DEFAULT_CURRENCY)
        self.refresh_total()
        self.refresh_weights()

    def refresh(self) -> None:
        self.load_lists()
        current = rates.current(self.ctx.db)
        self.rate_note.setText(rates.describe(self.ctx.db))
        if current and not self.pay_rate.hasFocus():
            self.pay_rate.setText(current["rate"])
