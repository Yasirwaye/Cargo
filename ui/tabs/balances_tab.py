from PySide6.QtWidgets import QWidget

from database.queries import shipments
from ui.dialogs.list_dialogs import SwapDialog
from ui.tabs.common import STATUS_NAMES, fill_table, make_table, money, selected_id, when
from ui.widgets import button, label, page_layout, panel, row


class BalancesTab(QWidget):
    """Who still owes money. Always one total per currency; KES and USD are never added together."""

    def __init__(self, ctx, window):
        super().__init__()
        self.ctx, self.window = ctx, window
        layout = page_layout(self)
        frame, box = panel("Money still owed")
        self.totals = label("", "figure")
        box.addWidget(self.totals)
        layout.addWidget(frame)
        self.table = make_table(["Reference", "Customer", "Status", "Currency", "Billed", "Paid", "Owed", "Date"], [170, 160, 100, 70, 110, 110, 110, 110])
        layout.addWidget(self.table)
        swap = button("Record a currency swap...", self.swap, "quiet")
        swap.setVisible((window.user or {}).get("role") in ("owner", "manager", "accountant") if getattr(window, "user", None) else False)
        self.swap_button = swap
        layout.addLayout(row(button("Open shipment", self.open, "secondary"), swap, 1))

    def swap(self) -> None:
        if SwapDialog(self.ctx, self.window.user, self).exec():
            self.window.data_changed()

    def refresh(self) -> None:
        self.swap_button.setVisible((self.window.user or {}).get("role") in ("owner", "manager", "accountant"))
        report = shipments.outstanding(self.ctx.db)
        parts = [f"{money(v['owed_minor'], code)} on {v['count']} shipment{'' if v['count'] == 1 else 's'}" for code, v in sorted(report["by_currency"].items())]
        self.totals.setText("     ".join(parts) if parts else "Nothing is owed.")
        rows = report["shipments"]
        fill_table(self.table, [[s["ref"], s["customer"] or "", STATUS_NAMES.get(s["status"], s["status"]), s["currency"], money(s["billed"], s["currency"]), money(s["paid"], s["currency"]),
                                 money(s["balance"], s["currency"]), when(s["created_at"])[:11]] for s in rows], right_aligned=(4, 5, 6), ids=[s["id"] for s in rows])

    def open(self) -> None:
        shipment_id = selected_id(self.table)
        if shipment_id:
            self.window.open_shipment(shipment_id)
