from PySide6.QtWidgets import QComboBox, QDialog, QLineEdit, QVBoxLayout

import config
from database.queries import money, payments, rates, shipments
from database.queries.permissions import NotAllowed
from database.queries import reference
from ui.widgets import button, label, row


class _Dialog(QDialog):
    def __init__(self, title: str, parent=None, width: int = 380):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(width)
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(22, 20, 22, 20)
        self.layout_.setSpacing(10)
        self.layout_.addWidget(label(title, "heading"))
        self.message = label("", "hint")
        self.message.setWordWrap(True)

    def finish(self, text: str, kind: str = "primary") -> None:
        self.layout_.addWidget(self.message)
        self.layout_.addLayout(row(button(text, self.submit, kind)))

    def submit(self) -> bool:
        try:
            self.run()
        except (ValueError, NotAllowed) as error:
            self.message.setText(str(error))
            return False
        self.accept()
        return True


class PaymentDialog(_Dialog):
    """Money received for one shipment, in either currency. In the other currency the exchange rate is asked for and recorded."""

    def __init__(self, ctx, user, shipment: dict, parent=None):
        super().__init__(f"Payment for {shipment['ref']}", parent)
        self.ctx, self.user, self.shipment = ctx, user, shipment
        balance = shipment["totals"]["balance_minor"]
        self.layout_.addWidget(label(f"Balance due: {money.format_money(balance, shipment['currency'])}", "itemName"))
        self.amount = QLineEdit(f"{balance / 100:.2f}" if balance > 0 else "")
        self.currency = QComboBox()
        for code in config.CURRENCIES:
            self.currency.addItem(code)
        self.currency.setCurrentText(shipment["currency"])
        self.method = QComboBox()
        for key, name in reference.payment_methods(ctx.db).items():
            self.method.addItem(name, key)
        self.reference = QLineEdit()
        self.reference.setPlaceholderText("Reference, for example the M-Pesa code")
        current = rates.current(ctx.db)
        self.rate = QLineEdit(current.get("rate", ctx.db.get_setting("last_usd_in_kes")))
        self.rate.setPlaceholderText("How many KES for 1 USD")
        self.rate_label = label(rates.describe(ctx.db), "caption")
        self.change_note = label("", "itemName")
        self.change_currency = QComboBox()
        for code in config.CURRENCIES:
            self.change_currency.addItem(f"Give the change in {code}", code)
        self.change_currency.setCurrentText(f"Give the change in {shipment['currency']}")
        self.layout_.addWidget(label("Amount", "caption"))
        self.layout_.addLayout(row(self.amount, self.currency))
        self.layout_.addWidget(label("Paid by", "caption"))
        for widget in (self.method, self.reference, self.rate_label, self.rate, self.change_note, self.change_currency):
            self.layout_.addWidget(widget)
        for signal in (self.amount.textChanged, self.rate.textChanged, self.currency.currentTextChanged, self.change_currency.currentTextChanged):
            signal.connect(self._update)
        self._update()
        self.finish("Save payment")

    def _excess(self):
        """How much of what the customer hands over is more than the balance, in the shipment's currency (or None)."""
        try:
            amount = money.to_minor(self.amount.text())
            pay, ship = self.currency.currentText(), self.shipment["currency"]
            converted = amount if pay == ship else money.convert(amount, money.rate_for(pay, ship, self.rate.text().strip()))
        except (ValueError, ArithmeticError):
            return None
        balance = self.shipment["totals"]["balance_minor"]
        return converted - balance if balance > 0 and converted > balance else None

    def _update(self) -> None:
        excess, ship = self._excess(), self.shipment["currency"]
        give = self.change_currency.currentData()
        self.change_note.setVisible(excess is not None)
        self.change_currency.setVisible(excess is not None)
        if excess is not None:
            shown = excess
            try:
                shown = excess if give == ship else money.convert(excess, money.rate_for(ship, give, self.rate.text().strip()))
                self.change_note.setText(f"More than the balance. Give back {money.format_money(shown, give)}.")
            except (ValueError, ArithmeticError):
                self.change_note.setText("More than the balance. Enter the rate to work out the change.")
        other = self.currency.currentText() != ship or (excess is not None and give != ship)
        self.rate.setVisible(other)
        self.rate_label.setVisible(other)

    def run(self) -> None:
        amount = money.to_minor(self.amount.text())
        excess = self._excess()
        give = self.change_currency.currentData() if excess is not None else None
        other = self.currency.currentText() != self.shipment["currency"] or (give is not None and give != self.shipment["currency"])
        rate = self.rate.text().strip() if other else None
        result = payments.record_payment(self.ctx.db, self.user["id"], self.shipment["id"], amount, self.currency.currentText(), self.method.currentData(), self.reference.text(),
                                         year=self.ctx.year(), usd_in_kes=rate, give_change_in=give)
        if other:
            self.ctx.db.set_setting("last_usd_in_kes", rate)
        self.receipt_no = result["receipt_no"]
        self.change = (result["change_minor"], result["change_currency"]) if result["change_minor"] else None


class ReverseDialog(_Dialog):
    def __init__(self, ctx, user, payment: dict, parent=None):
        super().__init__("Reverse a payment", parent)
        self.ctx, self.user, self.payment = ctx, user, payment
        self.layout_.addWidget(label(f"{money.format_money(payment['amount_minor'], payment['currency'])} ({payment['receipt_no'] or 'no receipt'}). The payment stays on record; a reversal is added.", "caption"))
        self.reason = QLineEdit()
        self.reason.setPlaceholderText("Why? For example: entered twice, wrong shipment")
        self.layout_.addWidget(self.reason)
        self.finish("Reverse payment", "secondary")

    def run(self) -> None:
        payments.reverse_payment(self.ctx.db, self.user["id"], self.payment["id"], self.reason.text())


class CarrierDialog(_Dialog):
    """Carrier details are typed in by hand after booking on the carrier's own website."""

    def __init__(self, ctx, user, shipment: dict, parent=None):
        super().__init__(f"Carrier for {shipment['ref']}", parent)
        self.ctx, self.user, self.shipment = ctx, user, shipment
        self.carrier = QComboBox()
        self.carrier.setEditable(True)
        self.carrier.addItems([""] + reference.carriers(ctx.db))
        self.carrier.setCurrentText(shipment["carrier"])
        self.service = QLineEdit(shipment["carrier_service"])
        self.service.setPlaceholderText("Service, for example Express")
        self.tracking = QLineEdit(shipment["tracking_no"])
        self.tracking.setPlaceholderText("The carrier's tracking number")
        for widget in (self.carrier, self.service, self.tracking):
            self.layout_.addWidget(widget)
        self.finish("Save")

    def run(self) -> None:
        shipments.update_fields(self.ctx.db, self.user["id"], self.shipment["id"], carrier=self.carrier.currentText().strip(), carrier_service=self.service.text().strip(),
                                tracking_no=self.tracking.text().strip())


class PackageDialog(_Dialog):
    """Add a package, or correct one's weight and size (a disagreement between two computers about the weight goes to a manager)."""

    def __init__(self, ctx, user, shipment: dict, package: dict = None, parent=None):
        super().__init__(f"{'Edit' if package else 'Add a package to'} {package['package_ref'][-3:] if package else shipment['ref']}", parent)
        self.ctx, self.user, self.shipment, self.package = ctx, user, shipment, package
        p = package or {}
        self.weight, self.length, self.width, self.height = QLineEdit(f"{p.get('weight_g', 0) / 1000:g}" if p else ""), QLineEdit(), QLineEdit(), QLineEdit()
        for edit, hint, key in ((self.weight, "Weight in kg", None), (self.length, "Length in cm", "length_mm"), (self.width, "Width in cm", "width_mm"), (self.height, "Height in cm", "height_mm")):
            edit.setPlaceholderText(hint)
            if key and p:
                edit.setText(f"{p[key] / 10:g}")
            self.layout_.addWidget(label(hint, "caption"))                        # a caption stays visible after the box is filled in
            self.layout_.addWidget(edit)
        self.inside = QLineEdit(p.get("description", ""))
        self.inside.setPlaceholderText("What is inside")
        self.layout_.addWidget(label("What is inside", "caption"))
        self.layout_.addWidget(self.inside)
        self.finish("Save package")

    def _number(self, edit, scale) -> int:
        text = edit.text().strip() or "0"
        try:
            return round(float(text) * scale)
        except ValueError:
            raise ValueError("Weight and size must be numbers.") from None

    def run(self) -> None:
        values = {"weight_g": self._number(self.weight, 1000), "length_mm": self._number(self.length, 10), "width_mm": self._number(self.width, 10), "height_mm": self._number(self.height, 10)}
        if self.package:
            if values["weight_g"] <= 0:
                raise ValueError("A package needs a weight.")
            shipments.update_package(self.ctx.db, self.user["id"], self.package["id"], **values, description=self.inside.text().strip())
        else:
            shipments.add_package(self.ctx.db, self.user["id"], self.shipment["id"], {**values, "description": self.inside.text()})


class ChargeDialog(_Dialog):
    def __init__(self, ctx, user, shipment: dict, parent=None):
        super().__init__(f"Add a charge to {shipment['ref']}", parent)
        self.ctx, self.user, self.shipment = ctx, user, shipment
        self.kind = QComboBox()
        for kind in shipments.CHARGE_KINDS:
            self.kind.addItem(kind.title(), kind)
        self.amount = QLineEdit()
        self.amount.setPlaceholderText(f"Amount in {shipment['currency']}")
        self.description = QLineEdit()
        self.description.setPlaceholderText("What is it for?")
        for widget in (self.kind, self.amount, self.description):
            self.layout_.addWidget(widget)
        self.finish("Add charge")

    def run(self) -> None:
        amount = money.to_minor(self.amount.text())
        kind = self.kind.currentData()
        shipments.add_charge(self.ctx.db, self.user["id"], self.shipment["id"], kind, -amount if kind == "discount" else amount, self.description.text())
