from PySide6.QtWidgets import QComboBox, QDialog, QLineEdit, QVBoxLayout

import config
from database.queries import money, payments, shipments
from database.queries.permissions import NotAllowed
from database.queries.reference import CARRIERS, PAYMENT_METHODS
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
        for key, name in PAYMENT_METHODS.items():
            self.method.addItem(name, key)
        self.reference = QLineEdit()
        self.reference.setPlaceholderText("Reference, for example the M-Pesa code")
        self.rate = QLineEdit(ctx.db.get_setting("last_usd_in_kes"))
        self.rate.setPlaceholderText("Today's rate: how many KES for 1 USD")
        self.rate_label = label("Exchange rate (KES for 1 USD)", "caption")
        self.layout_.addWidget(label("Amount", "caption"))
        self.layout_.addLayout(row(self.amount, self.currency))
        self.layout_.addWidget(label("Paid by", "caption"))
        for widget in (self.method, self.reference, self.rate_label, self.rate):
            self.layout_.addWidget(widget)
        self.currency.currentTextChanged.connect(self._toggle_rate)
        self._toggle_rate()
        self.finish("Save payment")

    def _toggle_rate(self) -> None:
        other = self.currency.currentText() != self.shipment["currency"]
        self.rate.setVisible(other)
        self.rate_label.setVisible(other)

    def run(self) -> None:
        amount = money.to_minor(self.amount.text())
        other = self.currency.currentText() != self.shipment["currency"]
        rate = self.rate.text().strip() if other else None
        result = payments.record_payment(self.ctx.db, self.user["id"], self.shipment["id"], amount, self.currency.currentText(), self.method.currentData(), self.reference.text(),
                                         year=self.ctx.year(), usd_in_kes=rate)
        if other:
            self.ctx.db.set_setting("last_usd_in_kes", rate)
        self.receipt_no = result["receipt_no"]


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
        self.carrier.addItems([""] + CARRIERS)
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
