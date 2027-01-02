from PySide6.QtCore import Qt
from PySide6.QtWidgets import QSizePolicy, QHeaderView, QComboBox, QLineEdit, QScrollArea, QSplitter, QVBoxLayout, QWidget

from database.queries import attachments, invoices, manifests, reference, shipments
from database.queries.permissions import NotAllowed
from ui.dialogs.attachment_dialogs import AddAttachmentDialog, ViewAttachmentDialog
from ui.dialogs.manifest_dialogs import UnlockDialog, VoidInvoiceDialog
from ui.dialogs.print_dialogs import PrintDialog
from ui.dialogs.shipment_dialogs import CarrierDialog, ChargeDialog, PackageDialog, PaymentDialog, ReverseDialog
from ui.styles.theme_engine import show_error, show_info
from ui.tabs.common import STATUS_NAMES, fill_table, fit_height, make_table, money, selected_id, when, place_split, remember_split
from ui.widgets import button, label, page_layout, panel, row


class ShipmentsTab(QWidget):
    def __init__(self, ctx, window):
        super().__init__()
        self.ctx, self.window, self.current = ctx, window, None
        layout = page_layout(self)
        top = QVBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search reference, customer, phone, recipient or tracking number")
        self.search.textChanged.connect(self.refresh)
        self.status = QComboBox()
        self.status.addItem("All statuses", None)
        for code, name in STATUS_NAMES.items():
            self.status.addItem(name, code)
        self.status.currentIndexChanged.connect(self.refresh)
        layout.addLayout(row(self.search, self.status))
        split = self.split = QSplitter(Qt.Orientation.Horizontal)
        self._sized = False
        remember_split(split, ctx, "shipments")
        self.list = make_table(["Reference", "Customer", "To", "Status", "Balance", "Date"], [170, 140, 130, 100, 110, 130])
        self.list.itemSelectionChanged.connect(self.show_selected)
        split.addWidget(self.list)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)          # if the detail is wider than its half, it scrolls: nothing is out of reach
        self.detail = QWidget()
        self.detail_layout = QVBoxLayout(self.detail)
        self.detail_layout.setContentsMargins(6, 0, 0, 0)
        scroll.setWidget(self.detail)
        split.addWidget(scroll)
        split.setChildrenCollapsible(False)
        for side in (self.list, scroll):                      # neither side asks for room: the page is shared 3 to 2, whatever the tables contain
            side.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        for column in (0, 3, 4, 5):
            self.list.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        self.detail_pane = scroll
        layout.addWidget(split, 1)
        self.show_detail(None)

    # ---- the list --------------------------------------------------------------------------------------------
    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._sized:                                   # the list takes the left 55 percent and the detail the right 45, like the design
            self._sized = True
            place_split(self.split)

    def refresh(self) -> None:
        keep = self.current
        rows = shipments.list_shipments(self.ctx.db, self.search.text(), self.status.currentData())
        fill_table(self.list, [[s["ref"], s["customer"] or "", f"{s['recipient'] or ''} ({s['destination_country']})", STATUS_NAMES.get(s["status"], s["status"]),
                                money(s["balance"], s["currency"]), when(s["created_at"])[:11]] for s in rows], right_aligned=(4,), ids=[s["id"] for s in rows])
        found = next((r for r in range(self.list.rowCount()) if self.list.item(r, 0).data(Qt.ItemDataRole.UserRole) == keep), None) if keep else None
        if found is None and self.list.rowCount():                      # the first one is shown, so the page is never half empty
            found = 0
            keep = self.list.item(0, 0).data(Qt.ItemDataRole.UserRole)
        if found is not None:
            self.list.blockSignals(True)
            self.list.selectRow(found)
            self.list.blockSignals(False)
        self.show_detail(keep if found is not None else None)         # always redrawn: re-selecting a selected row would not do it

    def show_selected(self) -> None:
        self.show_detail(selected_id(self.list))

    def open_shipment(self, shipment_id: str) -> None:
        self.search.clear()
        self.status.setCurrentIndex(0)
        self.refresh()
        for r in range(self.list.rowCount()):
            if self.list.item(r, 0).data(Qt.ItemDataRole.UserRole) == shipment_id:
                self.list.selectRow(r)

    # ---- the detail ------------------------------------------------------------------------------------------
    def show_detail(self, shipment_id) -> None:
        self.current = shipment_id
        while self.detail_layout.count():
            item = self.detail_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        if not shipment_id:
            self.detail_layout.addWidget(label("Choose a shipment from the list.", "caption"))
            self.detail_layout.addStretch()
            return
        s = shipments.get_shipment(self.ctx.db, shipment_id)
        self.shown = s
        user, can_edit = self.window.user or {}, not self.window.read_only
        role = user.get("role")
        t = s["totals"]
        frame, box = panel(f"{s['ref']}   {STATUS_NAMES.get(s['derived_status'], s['derived_status'])}")
        r, snd = s["recipient"], s["sender"]
        box.addWidget(label(f"From: {snd.get('name', '')}  {snd.get('phone', '')}\nTo: {r.get('name', '')}  {r.get('phone', '')}\n{r.get('address', '')}  {r.get('city', '')}, {r.get('country', '')}", "itemName"))
        box.addWidget(label(f"Contents: {s['contents_category'] or '-'}   Carrier: {s['carrier'] or 'not booked yet'} {s['carrier_service']}   Tracking: {s['tracking_no'] or '-'}", "caption"))
        if s["locked_at"]:
            locked = label(f"LOCKED since the handover to the carrier ({when(s['locked_at'])}). Carrier, tracking, weights and sizes cannot be changed.", "hint")
            locked.setWordWrap(True)
            box.addWidget(locked)
            if role in ("owner", "manager"):
                box.addLayout(row(button("Unlock (manager)...", self.unlock, "quiet"), 1))
        elif s["frozen"]:
            frozen_note = label("On a manifest: carrier, tracking, weights and sizes are frozen until it is handed over or the manifest is re-opened.", "hint")
            frozen_note.setWordWrap(True)
            box.addWidget(frozen_note)
        elif s["derived_status"] in ("HANDED_TO_CARRIER", "IN_TRANSIT", "DELIVERED") and role in ("owner", "manager"):
            box.addLayout(row(button("Lock again", self.lock_again, "quiet"), 1))
        self.notes = QLineEdit(s["notes"])
        self.notes.setPlaceholderText("Notes about this shipment")
        box.addLayout(row(self.notes, button("Save notes", self.save_notes, "quiet")))
        self.detail_layout.addWidget(frame)

        frame, box = panel("Packages")
        table = make_table(["Package", "Weight", "Billed weight", "Size (cm)", "Inside"])
        fill_table(table, [[p["package_ref"].split("-")[-1], f"{p['weight_g'] / 1000:g} kg", f"{p['chargeable_weight_g'] / 1000:g} kg", f"{p['length_mm'] / 10:g} x {p['width_mm'] / 10:g} x {p['height_mm'] / 10:g}",
                            p["description"] + (" (fragile)" if p["fragile"] else "")] for p in s["packages"]])
        fit_height(table, len(s["packages"]))
        self.package_table = table
        fill_ids = [p["id"] for p in s["packages"]]
        for r_, pid in enumerate(fill_ids):
            table.item(r_, 0).setData(Qt.ItemDataRole.UserRole, pid)
        box.addWidget(table)
        frozen = [] if not s["frozen"] else ["frozen"]
        box.addLayout(row(button("Add package", self.add_package, "quiet"), button("Edit selected package", self.edit_package, "quiet"), 1))
        if frozen:
            for widget in frame.findChildren(QWidget):
                if widget.objectName() == "quiet":
                    widget.setEnabled(False)
        self.detail_layout.addWidget(frame)

        frame, box = panel(f"Money   ({s['currency']})")
        for c in s["charges"]:
            box.addWidget(label(f"{c['kind'].title()} {c['description']}".strip() + f"   {money(c['amount_minor'], c['currency'])}", "itemName"))
        box.addWidget(label(f"Billed {money(t['billed_minor'], t['currency'])}   Paid {money(t['paid_minor'], t['currency'])}   Balance {money(t['balance_minor'], t['currency'])}", "amount"))
        self.pay_table = make_table(["Date", "Type", "Amount", "Paid by", "Receipt", "Rate used"])
        fill_table(self.pay_table, [[when(p["created_at"])[:11], "Reversal" if p["entry_type"] == "reversal" else ("Payment (reversed)" if p["reversed"] else "Payment"), money(p["amount_minor"], p["currency"]),
                                     reference.payment_label(self.ctx.db, p["method"]), p["receipt_no"] or "", p["rate_to_shipment_ccy"] if p["rate_to_shipment_ccy"] not in (None, "1") else ""] for p in s["payments"]],
                   right_aligned=(2,), ids=[p["id"] for p in s["payments"]])
        fit_height(self.pay_table, len(s["payments"]))
        box.addWidget(self.pay_table)
        for x in s["exchanges"]:
            if x["kind"] == "change_given":
                box.addWidget(label(f"Change given back: {money(x['to_amount_minor'], x['to_currency'])}  ({when(x['created_at'])[:11]})", "caption"))
        actions = [button("Add payment", self.add_payment, "secondary"), button("Add charge", self.add_charge, "quiet")]
        if role in ("owner", "manager", "accountant"):
            actions.append(button("Reverse selected payment", self.reverse_payment, "quiet"))
        actions.append(1)
        box.addLayout(row(*actions))
        self.detail_layout.addWidget(frame)

        frame, box = panel("Where it is")
        for e in s["events"]:
            flag = "   (flagged: waiting for a manager)" if e["validation_state"] == "flagged" else ""
            box.addWidget(label(f"{when(e['occurred_at'])}   {STATUS_NAMES.get(e['type'], e['type'])}   {e.get('actor') or ''}{flag}   {e.get('note') or ''}", "caption"))
        self.next = QComboBox()
        for status in shipments.next_statuses(s["derived_status"]):
            self.next.addItem(STATUS_NAMES.get(status, status), status)
        self.step_note = QLineEdit()
        self.step_note.setPlaceholderText("Note (optional)")
        if self.next.count():
            box.addLayout(row(self.next, self.step_note, button("Record this step", self.record_step, "secondary")))
        carrier_button = button("Carrier and tracking number...", self.edit_carrier, "quiet")
        carrier_button.setEnabled(not s["frozen"])
        box.addLayout(row(carrier_button, 1))
        self.detail_layout.addWidget(frame)

        frame, box = panel("Photos and files")
        self.files = attachments.for_shipment(self.ctx.db, s["id"])
        self.file_table = make_table(["File", "What", "Size", "Added by", "When"])
        fill_table(self.file_table, [[a["filename"], attachments.KINDS.get(a["kind"], a["kind"]) + ("" if a["here"] else " (not on this computer yet)"), f"{a['size_bytes'] // 1000} KB", a["who"] or "", when(a["created_at"])[:11]]
                                     for a in self.files], ids=[a["id"] for a in self.files])
        fit_height(self.file_table, len(self.files))
        box.addWidget(self.file_table)
        box.addLayout(row(button("View selected", self.view_file, "quiet"), button("Attach a file...", self.add_file, "quiet"), 1))
        self.detail_layout.addWidget(frame)

        frame, box = panel("Print")
        box.addLayout(row(button("Labels...", lambda: self.print_doc("label"), "secondary"), button("Master label...", lambda: self.print_doc("master_label"), "quiet"),
                          button("Consignment note...", lambda: self.print_doc("consignment_note"), "quiet"), button("Invoice...", self.invoice, "quiet"),
                          button("Receipt of selected payment...", lambda: self.print_doc("receipt"), "quiet"), 1))
        sheet = invoices.for_shipment(self.ctx.db, s["id"])
        for inv in sheet:
            box.addWidget(label(("Invoice " if inv["status"] == "issued" else "VOIDED invoice ") + invoices.describe(inv), "hint" if inv["status"] == "voided" else "caption"))
        if not sheet:
            box.addWidget(label("No invoice yet: 'Invoice...' issues one (with the next invoice number) from the charges as they are now.", "caption"))
        if any(i["status"] == "issued" for i in sheet) and role in ("owner", "manager"):
            box.addLayout(row(button("Void the invoice...", self.void_invoice, "quiet"), 1))
        self.detail_layout.addWidget(frame)
        self.detail_layout.addStretch()
        for widget in self.detail.findChildren(QWidget):
            if not can_edit and widget.objectName() in ("secondary", "quiet") and hasattr(widget, "setEnabled"):
                widget.setEnabled(False)

    # ---- actions ---------------------------------------------------------------------------------------------
    def _done(self) -> None:
        self.window.data_changed()

    def add_payment(self) -> None:
        dialog = PaymentDialog(self.ctx, self.window.user, self.shown, self)
        if dialog.exec():
            change = f"\n\nGIVE BACK {money(*dialog.change)}" if dialog.change else ""
            show_info(self, "Payment saved", f"Receipt {dialog.receipt_no}{change}")
            self._done()

    def add_package(self) -> None:
        if PackageDialog(self.ctx, self.window.user, self.shown, None, self).exec():
            self._done()

    def edit_package(self) -> None:
        package = next((p for p in self.shown["packages"] if p["id"] == selected_id(self.package_table)), None)
        if not package:
            show_info(self, "Edit a package", "Select a package in the table first.")
            return
        if PackageDialog(self.ctx, self.window.user, self.shown, package, self).exec():
            self._done()

    def save_notes(self) -> None:
        try:
            shipments.update_fields(self.ctx.db, self.window.user["id"], self.shown["id"], notes=self.notes.text())
        except (ValueError, NotAllowed) as error:
            show_error(self, "Notes", str(error))
            return
        self._done()

    def add_charge(self) -> None:
        if ChargeDialog(self.ctx, self.window.user, self.shown, self).exec():
            self._done()

    def reverse_payment(self) -> None:
        payment_id = selected_id(self.pay_table)
        payment = next((p for p in self.shown["payments"] if p["id"] == payment_id and p["entry_type"] == "payment"), None)
        if not payment:
            show_info(self, "Reverse a payment", "Select a payment in the table first.")
            return
        if ReverseDialog(self.ctx, self.window.user, payment, self).exec():
            self._done()

    def record_step(self) -> None:
        try:
            shipments.add_event(self.ctx.db, self.window.user["id"], self.shown["id"], self.next.currentData(), self.step_note.text())
        except (ValueError, NotAllowed) as error:
            show_error(self, "Record this step", str(error))
            return
        self._done()

    def add_file(self) -> None:
        if AddAttachmentDialog(self.ctx, self.window.user, self.shown, "document", self).exec():
            self._done()

    def view_file(self) -> None:
        chosen = next((a for a in self.files if a["id"] == selected_id(self.file_table)), None)
        if not chosen:
            show_info(self, "View", "Select a file in the table first.")
            return
        ViewAttachmentDialog(self.ctx, chosen, self).exec()

    def invoice(self) -> None:
        """Issue the shipment's invoice if it has none yet, then print (or save) it. Only one invoice is in force at a time."""
        from PySide6.QtWidgets import QMessageBox
        active = invoices.active_for(self.ctx.db, self.shown["id"])
        if not active:
            total = sum(c["amount_minor"] for c in self.shown["charges"])
            ask = QMessageBox.question(self, "Issue an invoice", f"Issue an invoice for {money(total, self.shown['currency'])} (the charges as they are now)? It gets the next invoice number and cannot be edited, only voided.")
            if ask != QMessageBox.StandardButton.Yes:
                return
            try:
                made = invoices.issue(self.ctx.db, self.window.user["id"], self.shown["id"], year=self.ctx.year())
            except (ValueError, NotAllowed) as error:
                show_error(self, "Invoice", str(error))
                return
            self.window.data_changed()
            active = invoices.get(self.ctx.db, made["id"])
        dialog = PrintDialog(self.ctx, self.window.user, "invoice", active["id"], title=f"Invoice {active['invoice_no']}", parent=self)
        if dialog.exec():
            self.window.data_changed()
            show_info(self, "Print", f"{dialog.result['pages']} page(s) done.")

    def void_invoice(self) -> None:
        active = invoices.active_for(self.ctx.db, self.shown["id"])
        if active and VoidInvoiceDialog(self.ctx, self.window.user, active, self).exec():
            self._done()

    def print_doc(self, doc_type: str) -> None:
        entity = self.shown["id"]
        if doc_type == "receipt":
            entity = selected_id(self.pay_table)
            if not any(p["id"] == entity and p["entry_type"] == "payment" for p in self.shown["payments"]):
                show_info(self, "Receipt", "Select a payment (not a reversal) in the Money table first.")
                return
        packages = [p for p in self.shown["packages"] if not p["voided_at"]]
        dialog = PrintDialog(self.ctx, self.window.user, doc_type, entity, packages=packages, parent=self)
        if dialog.exec():
            self.window.data_changed()
            show_info(self, "Print", f"{'Saved' if dialog.pdf_path or dialog.printer.currentData() == '__pdf__' else 'Sent to the printer'}: {dialog.result['pages']} page(s).")

    def unlock(self) -> None:
        if UnlockDialog(self.ctx, self.window.user, self.shown, self).exec():
            self._done()

    def lock_again(self) -> None:
        try:
            manifests.set_lock(self.ctx.db, self.window.user["id"], self.shown["id"], True)
        except (ValueError, NotAllowed) as error:
            show_error(self, "Lock", str(error))
            return
        self._done()

    def edit_carrier(self) -> None:
        if CarrierDialog(self.ctx, self.window.user, self.shown, self).exec():
            self._done()
