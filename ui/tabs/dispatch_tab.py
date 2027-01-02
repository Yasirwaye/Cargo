from PySide6.QtCore import Qt
from PySide6.QtWidgets import QSizePolicy, QHeaderView, QComboBox, QSplitter, QVBoxLayout, QWidget

from database.queries import manifests
from database.queries.permissions import NotAllowed
from ui.dialogs.manifest_dialogs import HandoverDialog, NewManifestDialog
from ui.dialogs.print_dialogs import PrintDialog
from ui.styles.theme_engine import show_error, show_info
from ui.tabs.common import clear_layout, fill_table, make_table, selected_id, when, place_split, remember_split
from ui.widgets import button, label, page_layout, panel, row

STATUS_TEXT = {"draft": "Being prepared", "sealed": "Sealed, ready to hand over", "dispatched": "Handed over", "cancelled": "Cancelled"}


class DispatchTab(QWidget):
    """Carrier manifests: pick packed shipments for one carrier, seal the list, count the parcels, hand them over. The handover locks the shipments' details."""

    def __init__(self, ctx, window):
        super().__init__()
        self.ctx, self.window, self.current = ctx, window, None
        layout = page_layout(self)
        self.waiting = label("", "caption")
        self.waiting.setWordWrap(True)
        layout.addWidget(self.waiting)
        layout.addLayout(row(button("New manifest...", self.new_manifest, "secondary"), 1))
        split = self.split = QSplitter(Qt.Orientation.Horizontal)
        self._sized = False
        remember_split(split, ctx, "dispatch")
        self.list = make_table(["Manifest", "Carrier", "Status", "Shipments", "Parcels", "Created"], [185, 80, 165, 80, 60, 100])
        self.list.itemSelectionChanged.connect(lambda: self.show_manifest(selected_id(self.list)))
        split.addWidget(self.list)
        self.detail = QWidget()
        self.detail_layout = QVBoxLayout(self.detail)
        self.detail_layout.setContentsMargins(6, 0, 0, 0)
        split.addWidget(self.detail)
        split.setChildrenCollapsible(False)
        for side in (self.list, self.detail):                      # neither side asks for room: the page is shared 3 to 2, whatever the tables contain
            side.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        for column in range(6):
            self.list.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.list.horizontalHeader().setStretchLastSection(True)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        self.detail_pane = self.detail
        layout.addWidget(split, 1)
        self.show_manifest(None)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._sized:                                   # the list takes the left 55 percent and the detail the right 45, like the design
            self._sized = True
            place_split(self.split)

    def refresh(self) -> None:
        keep = self.current
        rows = manifests.list_manifests(self.ctx.db)
        fill_table(self.list, [[m["manifest_no"], m["carrier"], STATUS_TEXT[m["status"]], m["shipments"], m["packages"], when(m["created_at"])[:11]] for m in rows], ids=[m["id"] for m in rows])
        found = next((r for r in range(self.list.rowCount()) if self.list.item(r, 0).data(Qt.ItemDataRole.UserRole) == keep), None) if keep else None
        if found is None and self.list.rowCount():                      # the first one is shown, so the page is never half empty
            found = 0
            keep = self.list.item(0, 0).data(Qt.ItemDataRole.UserRole)
        if found is not None:
            self.list.blockSignals(True)
            self.list.selectRow(found)
            self.list.blockSignals(False)
        stuck = manifests.packed_but_not_ready(self.ctx.db)
        self.waiting.setText("Packed, but cannot go on a manifest yet: " + ", ".join(f"{s['ref'][-10:]} (needs {s['missing']})" for s in stuck[:8]) if stuck else "")
        self.waiting.setVisible(bool(stuck))
        self.show_manifest(keep if found is not None else None)

    # ---- the detail ------------------------------------------------------------------------------------------
    def show_manifest(self, manifest_id) -> None:
        self.current = manifest_id
        clear_layout(self.detail_layout)
        if not manifest_id:
            self.detail_layout.addWidget(label("Choose a manifest, or make a new one.", "caption"))
            self.detail_layout.addStretch()
            return
        m = manifests.get_manifest(self.ctx.db, manifest_id)
        self.shown = m
        role, can_edit = (self.window.user or {}).get("role"), not self.window.read_only
        frame, box = panel(f"{m['manifest_no']}   {m['carrier']}")
        box.addWidget(label(f"{STATUS_TEXT[m['status']]}.  {m['packages']} parcel(s) on {len(m['shipments'])} shipment(s).", "itemName"))
        if m["notes"]:
            box.addWidget(label(m["notes"], "caption"))
        if m["handover"]:
            h = m["handover"]
            handed = label(f"Handed over {when(h['handed_at'])} by {h['by_name'] or ''} to {h['to_name']} {h['to_ref']}. Parcels counted: {h['package_count']}.", "caption")
            handed.setWordWrap(True)
            box.addWidget(handed)
        self.detail_layout.addWidget(frame)

        self.table = make_table(["Shipment", "To", "Tracking", "Parcels", "Weight"])
        fill_table(self.table, [[s["ref"][-18:], f"{s['recipient'] or ''} ({s['destination_country']})", s["tracking_no"], s["packages"], f"{(s['weight_g'] or 0) / 1000:g} kg"] for s in m["shipments"]],
                   ids=[s["id"] for s in m["shipments"]])
        self.detail_layout.addWidget(self.table)

        if m["status"] == "draft":
            self.ready = QComboBox()
            for s in manifests.ready_for(self.ctx.db, m["carrier"]):
                self.ready.addItem(f"{s['ref'][-18:]}  {s['recipient'] or ''}  ({s['packages']} parcel(s))", s["id"])
            if not self.ready.count():
                self.ready.addItem(f"No packed {m['carrier']} shipments with a tracking number are waiting", None)
            self.detail_layout.addLayout(row(self.ready, button("Add to manifest", self.add_shipment, "secondary")))
            self.detail_layout.addLayout(row(button("Take selected off", self.remove_shipment, "quiet"), button("Seal the manifest", self.seal, "primary"),
                                             button("Cancel this manifest", self.cancel, "quiet"), 1))
        elif m["status"] == "sealed":
            self.detail_layout.addLayout(row(button("Hand over to the carrier...", self.hand_over, "primary"),
                                             *( [button("Re-open (manager)", self.reopen, "quiet")] if role in ("owner", "manager") else [] ), 1))
            self.detail_layout.addWidget(label("Once handed over, the shipments' carrier, tracking, weights and sizes are locked.", "caption"))
        self.detail_layout.addLayout(row(button("Print manifest...", self.print_manifest, "secondary"), 1))
        self.detail_layout.addStretch()
        if not can_edit:
            for widget in self.detail.findChildren(QWidget):
                if widget.objectName() in ("primary", "secondary", "quiet"):
                    widget.setEnabled(False)

    # ---- actions ---------------------------------------------------------------------------------------------
    def _run(self, title: str, action, *args) -> bool:
        try:
            result = action(self.ctx.db, self.window.user["id"], *args)
        except (ValueError, NotAllowed) as error:
            show_error(self, title, str(error))
            return False
        self.window.data_changed()
        return result if result is not None else True

    def new_manifest(self) -> None:
        dialog = NewManifestDialog(self.ctx, self.window.user, self)
        if dialog.exec():
            self.window.data_changed()
            self.show_manifest(dialog.created["id"])
            self.refresh()
            self.select(dialog.created["id"])

    def select(self, manifest_id: str) -> None:
        for r in range(self.list.rowCount()):
            if self.list.item(r, 0).data(Qt.ItemDataRole.UserRole) == manifest_id:
                self.list.selectRow(r)

    def print_manifest(self) -> None:
        dialog = PrintDialog(self.ctx, self.window.user, "manifest", self.shown["id"], parent=self)
        if dialog.exec():
            self.window.data_changed()
            show_info(self, "Print", f"{dialog.result['pages']} page(s) done.")

    def add_shipment(self) -> None:
        if self.ready.currentData():
            self._run("Add to manifest", manifests.add_shipment, self.shown["id"], self.ready.currentData())

    def remove_shipment(self) -> None:
        sid = selected_id(self.table)
        if not sid:
            show_info(self, "Take off", "Select a shipment in the table first.")
            return
        self._run("Take off", manifests.remove_shipment, self.shown["id"], sid)

    def seal(self) -> None:
        if self._run("Seal the manifest", manifests.seal, self.shown["id"]):
            show_info(self, "Sealed", "Every shipment on it is now marked 'On manifest' and its details are frozen. Next: hand the parcels to the carrier.")

    def cancel(self) -> None:
        self._run("Cancel", manifests.cancel, self.shown["id"])

    def reopen(self) -> None:
        self._run("Re-open", manifests.reopen, self.shown["id"])

    def hand_over(self) -> None:
        if HandoverDialog(self.ctx, self.window.user, self.shown, self).exec():
            self.window.data_changed()
            show_info(self, "Handed over", "Recorded. The shipments are now 'With carrier' and locked.")
