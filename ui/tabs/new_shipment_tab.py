from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLineEdit, QListWidget, QPlainTextEdit, QScrollArea, QTableWidget,
                               QVBoxLayout, QWidget)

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
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        page = QWidget()
        centre = QHBoxLayout(page)                                  # one calm column in the middle of the page, like a checkout
        centre.setContentsMargins(10, 14, 10, 14)
        column = QWidget()
        column.setMaximumWidth(880)
        column.setMinimumWidth(560)
        stack = QVBoxLayout(column)
        stack.setContentsMargins(0, 0, 0, 0)
        stack.setSpacing(16)
        centre.addStretch(1)
        centre.addWidget(column, 100)
        centre.addStretch(1)
        scroll.setWidget(page)
        outer.addWidget(scroll, 1)
        stack.addWidget(label("New shipment", "shop"))
        stack.addWidget(label("Six short steps. Nothing is sent anywhere until you press Save, and it works without internet.", "caption"))

        def step(number: int, title: str, hint: str = ""):
            frame, box = panel()
            box.setSpacing(12)
            header = QHBoxLayout()
            circle = label(str(number), "stepNumber")
            header.addWidget(circle)
            header.addWidget(label(title, "step"))
            header.addStretch()
            box.addLayout(header)
            if hint:
                box.addWidget(label(hint, "caption"))
            stack.addWidget(frame)
            return frame, box

        # --- 1 who is sending ---
        _, box = step(1, "Who is sending it?", "Find the customer, or type a new one.")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search by name or phone")
        self.search.textChanged.connect(self.find_customers)
        self.matches = QListWidget()
        self.matches.setMaximumHeight(96)
        self.matches.hide()                                          # shown only when the search finds someone
        self.matches.itemClicked.connect(self.pick_customer)
        self.chosen = label("No customer chosen", "caption")
        self.new_name, self.new_phone = QLineEdit(), QLineEdit()
        self.new_name.setPlaceholderText("New customer: name")
        self.new_phone.setPlaceholderText("Phone")
        self.new_phone.textChanged.connect(self.warn_duplicate)
        self.duplicate = label("", "hint")
        self.duplicate.setWordWrap(True)
        box.addWidget(self.search)
        box.addWidget(self.matches)
        box.addWidget(self.chosen)
        box.addLayout(row(self.new_name, self.new_phone))
        box.addWidget(self.duplicate)

        # --- 2 where is it going ---
        _, box = step(2, "Where is it going?")
        self.r_name, self.r_phone, self.r_address, self.r_city = QLineEdit(), QLineEdit(), QLineEdit(), QLineEdit()
        for edit, hint in ((self.r_name, "Recipient's name"), (self.r_phone, "Recipient's phone"), (self.r_address, "Address"), (self.r_city, "City")):
            edit.setPlaceholderText(hint)
        self.r_country = QComboBox()
        self.r_country.setEditable(True)
        self.r_country.addItems(COUNTRIES)
        self.r_country.setCurrentIndex(-1)
        self.r_country.lineEdit().setPlaceholderText("Country")
        box.addLayout(row(self.r_name, self.r_phone))
        box.addWidget(self.r_address)
        box.addLayout(row(self.r_city, self.r_country))

        # --- 3 packages ---
        _, box = step(3, "Packages", "Weigh and measure each package. The billed weight is worked out for you.")
        self.packages = QTableWidget(0, 6)
        self.packages.setHorizontalHeaderLabels(["Weight", "Length", "Width", "Height", "What is inside", "Fragile"])
        self.packages.verticalHeader().hide()
        self.packages.verticalHeader().setDefaultSectionSize(48)
        self.packages.setShowGrid(False)
        self.packages.horizontalHeader().setStretchLastSection(False)
        self.packages.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.packages.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.packages.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        self.packages.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        box.addWidget(self.packages)
        self.chargeable = label("", "caption")
        self.chargeable.setWordWrap(True)
        box.addWidget(self.chargeable)
        box.addLayout(row(button("+ Add another package", self.add_package, "secondary"), button("Remove last", self.remove_package, "quiet"), 1))
        self.add_package()

        # --- 4 what is inside ---
        _, box = step(4, "What is inside?")
        self.categories = {}
        self.category = QComboBox()
        self.category.setPlaceholderText("What kind of goods? (choose one)")
        self.category.currentTextChanged.connect(self.category_warning)
        self.warning = label("", "hint")
        self.warning.setWordWrap(True)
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
        for widget in (self.category, self.warning, self.notes, self.booked, self.carrier_box):
            box.addWidget(widget)

        # --- 5 price ---
        _, box = step(5, "Price", "Leave a line empty if it does not apply.")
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
        _, box = step(6, "Payment")
        self.pay_now = QCheckBox("The customer pays now")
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
        box.addWidget(self.pay_now)
        box.addWidget(self.pay_box)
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
                item = self.matches.addItem(f"{c['name']}   {c['phone'] or ''}")
                self.matches.item(self.matches.count() - 1).setData(256, c["id"])
        self.matches.setVisible(self.matches.count() > 0)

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
            box.setSuffix(" kg" if c == 0 else " cm")
            box.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)                # plain boxes with the unit inside, like a checkout form
            box.setRange(0, 5000)
            box.valueChanged.connect(self.refresh_weights)
            self.packages.setCellWidget(r, c, box)
        self.packages.setCellWidget(r, 4, QLineEdit())
        self.packages.setCellWidget(r, 5, QCheckBox())
        self._fit_packages()

    def _fit_packages(self) -> None:
        height = self.packages.horizontalHeader().height() + 8 + 48 * self.packages.rowCount()
        self.packages.setMinimumHeight(height)
        self.packages.setMaximumHeight(height)

    def remove_package(self) -> None:
        if self.packages.rowCount() > 1:
            self.packages.removeRow(self.packages.rowCount() - 1)
            self._fit_packages()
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
        for box, entries in ((self.category, [(n, n) for n in self.categories]), (self.carrier, [(n, n) for n in reference.carriers(self.ctx.db)]),
                             (self.pay_method, [(n, c) for c, n in reference.payment_methods(self.ctx.db).items()])):
            keep_text, keep_data = box.currentText(), box.currentData()
            box.blockSignals(True)
            box.clear()
            for text, data in entries:
                box.addItem(text, data)
            index = box.findData(keep_data) if keep_data is not None else box.findText(keep_text)
            box.setCurrentIndex(index if index >= 0 else (0 if box is self.pay_method else -1))       # goods and carrier start unchosen, with a hint showing
            if index < 0 and box is self.carrier:
                box.setEditText("")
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
        self.matches.hide()
        self.chosen.setText("No customer chosen")
        self.r_country.setCurrentIndex(-1)
        self.category.setCurrentIndex(-1)
        self.carrier.setCurrentIndex(-1)
        self.carrier.setEditText("")
        self.notes.clear()
        self.packages.setRowCount(0)
        self.add_package()
        self.currency.setCurrentText(config.DEFAULT_CURRENCY)
        self.booked.setChecked(False)                      # the optional parts fold away again
        self.pay_now.setChecked(False)
        self.refresh_total()
        self.refresh_weights()

    def refresh(self) -> None:
        self.load_lists()
        current = rates.current(self.ctx.db)
        self.rate_note.setText(rates.describe(self.ctx.db))
        if current and not self.pay_rate.hasFocus():
            self.pay_rate.setText(current["rate"])
