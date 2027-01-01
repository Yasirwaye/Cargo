from PySide6.QtWidgets import QLineEdit, QScrollArea, QVBoxLayout, QWidget

import config
from database.queries import dayclose, money as money_module, rates
from database.queries.permissions import NotAllowed
from ui.dialogs.operations_dialogs import _Dialog
from ui.styles.theme_engine import show_error, show_info
from ui.tabs.common import fill_table, make_table, money, selected_id, when
from ui.widgets import button, colour, label, page_layout, panel, row


class DecisionDialog(_Dialog):
    def __init__(self, ctx, user, closing: dict, approve: bool, parent=None):
        super().__init__(("Approve" if approve else "Reject") + f" the {closing['currency']} count for {closing['business_date']}", parent)
        self.ctx, self.user, self.closing, self.approve = ctx, user, closing, approve
        self.layout_.addWidget(label(f"Expected {money(closing['expected_minor'], closing['currency'])}, counted {money(closing['counted_minor'], closing['currency'])}, "
                                     f"difference {money(closing['variance_minor'], closing['currency'])}. {closing['note']}", "caption"))
        self.note = QLineEdit()
        self.note.setPlaceholderText("Note (required when rejecting)")
        self.layout_.addWidget(self.note)
        self.finish("Approve" if approve else "Reject", "primary" if approve else "secondary")

    def run(self) -> None:
        dayclose.decide(self.ctx.db, self.user["id"], self.closing["id"], self.approve, self.note.text())


class DayCloseTab(QWidget):
    """Count the cash drawer at the end of the day, one count per currency. A manager approves. Only CASH is counted."""

    def __init__(self, ctx, window):
        super().__init__()
        self.ctx, self.window = ctx, window
        outer = QVBoxLayout(self)                      # two currencies and a history do not fit one screen: the page scrolls
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        body = QWidget()
        scroll.setWidget(body)
        outer.addWidget(scroll)
        layout = page_layout(body)
        self.day = QLineEdit(rates.business_date())
        self.day.editingFinished.connect(self.refresh)
        layout.addLayout(row(label("Day (YYYY-MM-DD)", "caption"), self.day, button("Today", self.today, "quiet"), 1))
        self.boxes, self.inputs = {}, {}
        for currency in dayclose.CURRENCIES:
            frame, box = panel(f"{currency} cash")
            self.boxes[currency] = (frame, box)
            detail = label("", "caption")
            detail.setWordWrap(True)
            expected = label("", "figure")
            counted, note = QLineEdit(), QLineEdit()
            counted.setPlaceholderText(f"Cash counted in the {currency} drawer")
            note.setPlaceholderText("Why is it over or short? (required when it does not match)")
            variance = label("", "itemName")
            counted.textChanged.connect(self.show_variance)
            self.inputs[currency] = {"detail": detail, "expected": expected, "counted": counted, "note": note, "variance": variance, "status": label("", "hint")}
            for w in (expected, detail, counted, variance, note, self.inputs[currency]["status"]):
                box.addWidget(w)
            layout.addWidget(frame)
        self.close_button = button("Close the day", self.close_day, "primary")
        self.message = label("", "hint")
        layout.addLayout(row(self.close_button, 1))
        layout.addWidget(self.message)
        layout.addWidget(label("M-Pesa, bank transfers and cards are not in the drawer, so they are not counted here.", "caption"))
        self.history = make_table(["Day", "Currency", "Expected", "Counted", "Difference", "Status", "Counted by", "Decided by"], [90, 70, 110, 110, 100, 90, 140, 140])
        self.approve_frame, box = panel("Counts waiting for approval and recent closings")
        self.history.setMinimumHeight(220)
        box.addWidget(self.history)
        self.approve_button = button("Approve selected...", lambda: self.decide(True), "secondary")
        self.reject_button = button("Reject selected...", lambda: self.decide(False), "quiet")
        box.addLayout(row(self.approve_button, self.reject_button, 1))
        layout.addWidget(self.approve_frame)

    def today(self) -> None:
        self.day.setText(rates.business_date())
        self.refresh()

    def _day(self) -> str:
        return self.day.text().strip() or rates.business_date()

    def refresh(self) -> None:
        day = self._day()
        try:
            figures = dayclose.expected(self.ctx.db, day)
        except ValueError:
            self.message.setText("Write the day like 2027-01-31.")
            return
        self.message.setText("")
        closed = {c["currency"]: c for c in dayclose.closings(self.ctx.db, day) if c["status"] != "rejected"}
        open_any = False
        for currency, w in self.inputs.items():
            f = figures[currency]
            w["expected"].setText(f"Should be in the drawer: {money(f['expected'], currency)}")
            w["detail"].setText(f"Cash received {money(f['cash_received'], currency)}, reversed {money(f['cash_reversed'], currency)}, change given {money(f['change_given'], currency)}, "
                                f"swapped in {money(f['swap_in'], currency)}, swapped out {money(f['swap_out'], currency)}")
            c = closed.get(currency)
            for key in ("counted", "note"):
                w[key].setEnabled(c is None)
            if c:
                w["counted"].setText(f"{c['counted_minor'] / 100:.2f}")
                w["note"].setText(c["note"])
                w["status"].setText(f"Closed by {c['closer']}: {c['status']}" + (f" by {c['decider']}" if c["decider"] else ""))
            else:
                w["status"].setText("")
                open_any = True
        self.show_variance()
        self.close_button.setEnabled(open_any and not self.window.read_only)
        manager = (self.window.user or {}).get("role") in ("owner", "manager")
        rows = dayclose.closings(self.ctx.db)
        fill_table(self.history, [[c["business_date"], c["currency"], money(c["expected_minor"], c["currency"]), money(c["counted_minor"], c["currency"]), money(c["variance_minor"], c["currency"]),
                                   c["status"].title(), c["closer"] or "", c["decider"] or ""] for c in rows], right_aligned=(2, 3, 4), ids=[c["id"] for c in rows])
        self.rows = rows
        self.approve_button.setVisible(manager)
        self.reject_button.setVisible(manager)

    def show_variance(self) -> None:
        figures = None
        try:
            figures = dayclose.expected(self.ctx.db, self._day())
        except ValueError:
            return
        for currency, w in self.inputs.items():
            text = w["counted"].text().strip()
            if not text or not w["counted"].isEnabled():
                w["variance"].setText("")
                continue
            try:
                diff = money_module.to_minor(text) - figures[currency]["expected"]
            except ValueError:
                w["variance"].setText("Type the amount as a number.")
                continue
            w["variance"].setText("Matches." if diff == 0 else f"{'Over' if diff > 0 else 'Short'} by {money(abs(diff), currency)}")
            colour(w["variance"], "SUCCESS" if diff == 0 else "WARNING")

    def close_day(self) -> None:
        counts = {}
        try:
            for currency, w in self.inputs.items():
                if w["counted"].isEnabled() and w["counted"].text().strip():
                    counts[currency] = {"counted_minor": money_module.to_minor(w["counted"].text()), "note": w["note"].text()}
            if not counts:
                raise ValueError("Type the cash you counted for at least one currency.")
            dayclose.close_day(self.ctx.db, self.window.user["id"], self._day(), counts)
        except (ValueError, NotAllowed) as error:
            self.message.setText(str(error))
            return
        self.message.setText("")
        self.window.data_changed()
        show_info(self, "Day closed", "The count is saved. A manager must approve it.")

    def decide(self, approve: bool) -> None:
        closing = next((c for c in getattr(self, "rows", []) if c["id"] == selected_id(self.history)), None)
        if not closing or closing["status"] != "pending":
            show_info(self, "Approval", "Select a count that is waiting for approval.")
            return
        if DecisionDialog(self.ctx, self.window.user, closing, approve, self).exec():
            self.window.data_changed()
