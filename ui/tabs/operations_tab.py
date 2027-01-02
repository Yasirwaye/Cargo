from PySide6.QtCore import Qt
from PySide6.QtWidgets import QSizePolicy, QHeaderView, QComboBox, QScrollArea, QSplitter, QVBoxLayout, QWidget

from database.queries import operations, shipments
from database.queries.permissions import NotAllowed
from ui.dialogs.operations_dialogs import DeliveryDialog, PackDialog, StepDialog
from ui.styles.theme_engine import show_error, show_info
from ui.tabs.common import STATUS_NAMES, clear_layout, fill_table, make_table, selected_id, when, place_split, remember_split
from ui.widgets import button, colour, label, page_layout, panel, row

STEP_NAMES = {"CREATED": "Registered", "DELIVERY_CONFIRMED": "Delivery confirmed", "ON_MANIFEST": "Put on manifest", "OFF_MANIFEST": "Taken off manifest", "HANDOVER": "Handed over to the carrier", "PHOTO": "Delivery photo attached", "FILE": "File attached"}


class OperationsTab(QWidget):
    """The warehouse floor: what is waiting where and for how long, and the next action for each parcel."""

    def __init__(self, ctx, window):
        super().__init__()
        self.ctx, self.window, self.current = ctx, window, None
        layout = page_layout(self)
        self.summary = label("", "itemName")
        self.stage = QComboBox()
        self.stage.addItem("Everything open", None)
        for key, title, _ in operations.STAGES:
            self.stage.addItem(title, key)
        self.stage.currentIndexChanged.connect(self.refresh)
        layout.addWidget(self.summary)
        layout.addLayout(row(self.stage, 1))
        split = self.split = QSplitter(Qt.Orientation.Horizontal)
        self._sized = False
        remember_split(split, ctx, "operations")
        self.table = make_table(["Reference", "Recipient", "Status", "Days", "Carrier"], [170, 150, 110, 55, 90])
        self.table.itemSelectionChanged.connect(lambda: self.show_detail(selected_id(self.table)))
        split.addWidget(self.table)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)          # if the detail is wider than its half, it scrolls: nothing is out of reach
        self.detail = QWidget()
        self.detail_layout = QVBoxLayout(self.detail)
        scroll.setWidget(self.detail)
        split.addWidget(scroll)
        split.setChildrenCollapsible(False)
        for side in (self.table, scroll):                      # neither side asks for room: the page is shared 3 to 2, whatever the tables contain
            side.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        for column in (0, 2, 3, 4):
            self.table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        self.detail_pane = scroll
        layout.addWidget(split, 1)
        self.show_detail(None)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._sized:                                   # the list takes the left 55 percent and the detail the right 45, like the design
            self._sized = True
            place_split(self.split)

    def refresh(self) -> None:
        keep = self.current
        board = operations.board(self.ctx.db)
        shown = [s for key, items in board.items() for s in items if self.stage.currentData() in (None, key)]
        shown.sort(key=lambda s: -s["days"])
        fill_table(self.table, [[s["ref"], f"{s['recipient'] or ''} ({s['country'] or ''})", STATUS_NAMES.get(s["status"], s["status"]), f"{s['days']}{'  !' if s['old'] else ''}", s["carrier"]] for s in shown],
                   right_aligned=(3,), ids=[s["id"] for s in shown])
        counts = {key: len(items) for key, items in board.items()}
        old = sum(1 for items in board.values() for s in items if s["old"])
        self.summary.setText(f"Waiting {counts['waiting']}   At the branch {counts['branch']}   On hold or problem {counts['problem']}   With the carrier {counts['carrier']}"
                             + (f"      {old} parcel(s) have been in the same step for {operations.RULES['aging_days_warning']} days or more (marked !)" if old else ""))
        found = next((r for r in range(self.table.rowCount()) if self.table.item(r, 0).data(Qt.ItemDataRole.UserRole) == keep), None) if keep else None
        if found is None and self.table.rowCount():                      # the first one is shown, so the page is never half empty
            found = 0
            keep = self.table.item(0, 0).data(Qt.ItemDataRole.UserRole)
        if found is not None:
            self.table.blockSignals(True)
            self.table.selectRow(found)
            self.table.blockSignals(False)
        self.show_detail(keep if found is not None else None)

    # ---- the detail ------------------------------------------------------------------------------------------
    NEXT = {"CREATED": "Next: receive the parcel when it arrives, then weigh and pack it.",
            "RECEIVED": "Next: weigh and pack it (press Weigh and pack).",
            "PACKED": "Next: type in the carrier and the tracking number, then put the parcel on a manifest and hand the manifest to the carrier (Warehouse > Dispatch).",
            "MANIFESTED": "Next: when the courier collects the manifest, open Warehouse > Dispatch and press Hand over. The parcel then shows With the carrier.",
            "HANDED_TO_CARRIER": "Next: press Tracking update: in transit when the carrier reports it moving, then Confirm delivery when the receiver has it.",
            "IN_TRANSIT": "Next: press Confirm delivery when the receiver has the parcel: write who received it and the date (and add a photo under Shipments).",
            "EXCEPTION": "A problem was reported. When it is sorted out, record In transit or Confirm delivery.",
            "ON_HOLD": "On hold. Release it when it can continue.",
            "DELIVERED": "Done. If money is still owed, open Shipments and press Add payment."}

    def next_step_box(self, shipment: dict, status: str):
        from PySide6.QtWidgets import QFrame, QHBoxLayout
        frame = QFrame()
        frame.setObjectName("panel")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(16, 10, 16, 12)
        layout.setSpacing(8)
        message = self.NEXT.get(status, "")
        if status == "PACKED" and shipment["carrier"] and shipment["tracking_no"]:
            message = "Next: put the parcel on a manifest for " + shipment["carrier"] + " and hand the manifest to the carrier (Warehouse > Dispatch)."
        text = label(message, "itemName")
        text.setWordWrap(True)
        layout.addWidget(text)
        buttons = []
        if status == "PACKED":
            if not shipment["carrier"] or not shipment["tracking_no"]:
                buttons.append(button("Type in carrier and tracking...", self.set_carrier, "secondary"))
            buttons.append(button("Go to Dispatch", lambda: self.window.go("dispatch"), "primary" if shipment["carrier"] and shipment["tracking_no"] else "quiet"))
        elif status == "MANIFESTED":
            buttons.append(button("Go to Dispatch", lambda: self.window.go("dispatch"), "primary"))
        elif status == "DELIVERED":
            buttons.append(button("Open in Shipments", lambda: self.window.open_shipment(shipment["id"]), "secondary"))
        if buttons:
            layout.addLayout(row(*buttons, 1))
        return frame

    def set_carrier(self) -> None:
        from ui.dialogs.shipment_dialogs import CarrierDialog
        if CarrierDialog(self.ctx, self.window.user, self.shown, self).exec():
            self.window.data_changed()
            self.show_detail(self.current)

    def show_detail(self, shipment_id) -> None:
        self.current = shipment_id
        clear_layout(self.detail_layout)
        if not shipment_id:
            self.detail_layout.addWidget(label("Choose a parcel from the list.", "caption"))
            self.detail_layout.addStretch()
            return
        s = shipments.get_shipment(self.ctx.db, shipment_id)
        self.shown = s
        status = s["derived_status"]
        frame, box = panel(f"{s['ref']}   {STATUS_NAMES.get(status, status)}")
        r = s["recipient"]
        box.addWidget(label(f"To: {r.get('name', '')}  {r.get('phone', '')}, {r.get('city', '')} {r.get('country', '')}\nCarrier: {s['carrier'] or 'not booked yet'}   Tracking: {s['tracking_no'] or '-'}   "
                            f"Packages: {len([p for p in s['packages'] if not p['voided_at']])}", "itemName"))
        self.detail_layout.addWidget(frame)
        self.detail_layout.addWidget(self.next_step_box(s, status))
        actions = []
        if status == "CREATED":
            actions.append(button("Receive at the branch", self.receive, "primary"))
        if status in ("RECEIVED", "PACKED", "ON_HOLD") and "PACKED" in shipments.next_statuses(status):
            actions.append(button("Weigh and pack...", self.pack, "primary" if status == "RECEIVED" else "secondary"))
        if status in ("RECEIVED", "PACKED"):
            actions.append(button("Put on hold...", lambda: self.step(["ON_HOLD"], "Put on hold"), "quiet"))
        if status == "ON_HOLD":
            actions.append(button("Release or cancel...", lambda: self.step(shipments.next_statuses(status), "Release from hold"), "secondary"))
        if status in ("HANDED_TO_CARRIER", "IN_TRANSIT", "EXCEPTION"):
            actions.append(button("Confirm delivery...", self.deliver, "primary"))
            if status == "HANDED_TO_CARRIER":
                actions.append(button("Tracking update: in transit...", lambda: self.step(["IN_TRANSIT"], "Tracking update"), "secondary"))
            if status != "EXCEPTION":
                actions.append(button("Report a problem...", lambda: self.step(["EXCEPTION"], "Report a problem"), "quiet"))
            else:
                actions.append(button("Problem solved, in transit again", lambda: self.step(["IN_TRANSIT"], "Back in transit"), "secondary"))
                actions.append(button("Returned or lost...", lambda: self.step(["RETURNED", "CLOSED_LOST"], "Close the shipment"), "quiet"))
        if status == "MANIFESTED":
            actions.append(label("On a sealed manifest: hand it over in the Dispatch tab.", "caption"))
        if actions:
            self.detail_layout.addLayout(row(*actions, 1))
        self._custody(s)
        self.detail_layout.addStretch()
        if self.window.read_only:
            for w in self.detail.findChildren(QWidget):
                if w.objectName() in ("primary", "secondary", "quiet"):
                    w.setEnabled(False)

    def _custody(self, s: dict) -> None:
        trail = operations.custody(self.ctx.db, s["id"])
        frame, box = panel("Who had it, and when")
        self.which = QComboBox()
        self.which.addItem("Whole shipment", None)
        for pid, p in trail["packages"].items():
            self.which.addItem(f"Package {p['ref'][-3:]}", pid)
        self.trail = trail
        self.timeline = QVBoxLayout()
        box.addWidget(self.which)
        box.addLayout(self.timeline)
        self.which.currentIndexChanged.connect(self._draw_timeline)
        self.detail_layout.addWidget(frame)
        self._draw_timeline()

    def _draw_timeline(self) -> None:
        clear_layout(self.timeline)
        pid = self.which.currentData()
        steps = self.trail["shipment"] if pid is None else self.trail["packages"][pid]["steps"]
        for step in steps:
            name = STEP_NAMES.get(step["what"]) or STATUS_NAMES.get(step["what"], step["what"])
            flag = "   (flagged: waiting for a manager)" if step["flagged"] else ""
            self.timeline.addWidget(label(f"{when(step['at'])}   {name}   {step['who']}{flag}   {step['note']}".rstrip(), "caption"))

    # ---- actions ---------------------------------------------------------------------------------------------
    def _done(self) -> None:
        self.window.data_changed()

    def receive(self) -> None:
        try:
            operations.receive(self.ctx.db, self.window.user["id"], self.shown["id"])
        except (ValueError, NotAllowed) as error:
            show_error(self, "Receive", str(error))
            return
        self._done()

    def pack(self) -> None:
        if PackDialog(self.ctx, self.window.user, self.shown, self).exec():
            self._done()

    def step(self, choices: list, title: str) -> None:
        if StepDialog(self.ctx, self.window.user, self.shown, choices, title, self).exec():
            self._done()

    def deliver(self) -> None:
        if DeliveryDialog(self.ctx, self.window.user, self.shown, self).exec():
            self._done()
            show_info(self, "Delivered", "Recorded. The shipment is now Delivered.")
