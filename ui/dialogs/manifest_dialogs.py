from PySide6.QtWidgets import QComboBox, QLineEdit, QPlainTextEdit

from database.queries import manifests, reference
from ui.dialogs.shipment_dialogs import _Dialog


class NewManifestDialog(_Dialog):
    """One manifest is for ONE carrier."""

    def __init__(self, ctx, user, parent=None):
        super().__init__("New manifest", parent)
        self.ctx, self.user = ctx, user
        self.carrier = QComboBox()
        self.carrier.setEditable(True)
        self.carrier.addItems(reference.carriers(ctx.db))
        self.notes = QLineEdit()
        self.notes.setPlaceholderText("Notes (optional)")
        self.layout_.addWidget(self.carrier)
        self.layout_.addWidget(self.notes)
        self.finish("Create manifest")

    def run(self) -> None:
        self.created = manifests.create(self.ctx.db, self.user["id"], self.carrier.currentText(), self.notes.text(), year=self.ctx.year())


class HandoverDialog(_Dialog):
    """The handover: who took the parcels, and the number counted by hand. It must match the manifest."""

    def __init__(self, ctx, user, manifest: dict, parent=None):
        super().__init__(f"Hand over {manifest['manifest_no']}", parent)
        self.ctx, self.user, self.manifest = ctx, user, manifest
        from ui.widgets import label
        self.layout_.addWidget(label(f"{manifest['packages']} parcel(s) on {len(manifest['shipments'])} shipment(s) for {manifest['carrier']}. Count the parcels you are handing over and type the number.", "caption"))
        self.counted = QLineEdit()
        self.counted.setPlaceholderText("Parcels counted")
        self.who = QLineEdit()
        self.who.setPlaceholderText("Name of the person who took them")
        self.ref = QLineEdit()
        self.ref.setPlaceholderText("Their ID, vehicle or the carrier's pickup number (optional)")
        for widget in (self.counted, self.who, self.ref):
            self.layout_.addWidget(widget)
        self.finish("Hand over now")

    def run(self) -> None:
        text = self.counted.text().strip()
        if not text.isdigit():
            raise ValueError("Type the number of parcels you counted.")
        manifests.dispatch(self.ctx.db, self.user["id"], self.manifest["id"], self.who.text(), self.ref.text(), int(text))


class VoidInvoiceDialog(_Dialog):
    def __init__(self, ctx, user, invoice: dict, parent=None):
        super().__init__(f"Void invoice {invoice['invoice_no']}", parent)
        self.ctx, self.user, self.invoice = ctx, user, invoice
        from ui.widgets import label
        self.layout_.addWidget(label("The invoice stays on record marked VOIDED and its number is never used again. Voiding it does not change what the customer owes: that comes from the charges and payments. "
                                     "After voiding you can issue a new invoice.", "caption"))
        self.reason = QLineEdit()
        self.reason.setPlaceholderText("Why is it being voided? (required)")
        self.layout_.addWidget(self.reason)
        self.finish("Void this invoice", "secondary")

    def run(self) -> None:
        from database.queries import invoices
        invoices.void(self.ctx.db, self.user["id"], self.invoice["id"], self.reason.text())


class UnlockDialog(_Dialog):
    def __init__(self, ctx, user, shipment: dict, parent=None):
        super().__init__(f"Unlock {shipment['ref']}", parent)
        self.ctx, self.user, self.shipment = ctx, user, shipment
        from ui.widgets import label
        self.layout_.addWidget(label("This shipment was handed to the carrier. Unlock it only to correct a mistake. The reason is kept on record.", "caption"))
        self.reason = QLineEdit()
        self.reason.setPlaceholderText("Why is it being unlocked?")
        self.layout_.addWidget(self.reason)
        self.finish("Unlock", "secondary")

    def run(self) -> None:
        manifests.set_lock(self.ctx.db, self.user["id"], self.shipment["id"], False, self.reason.text())
