from datetime import date

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget

from ui.tabs.common import clear_layout
from ui.widgets import button, label, page_layout, panel

FEATURE_NAMES = {"viewer": "Phone viewer", "reports": "Reports", "attachments": "Photos and files", "invoices": "Invoices"}


class SubscriptionTab(QWidget):
    """Where the service stands: paid until when, how many days are left, and who to call."""

    def __init__(self, ctx, window):
        super().__init__()
        self.ctx, self.window = ctx, window
        layout = page_layout(self)
        layout.addWidget(label("Your Labuuh Cargo service for this branch.", "pageSub"))
        self.card, self.box = panel("Status")
        layout.addWidget(self.card)
        self.more, self.more_box = panel("What is included")
        layout.addWidget(self.more)
        layout.addStretch(1)

    def refresh(self) -> None:
        clear_layout(self.box)
        clear_layout(self.more_box)
        self.box.addWidget(label("Status", "heading"))
        self.more_box.addWidget(label("What is included", "heading"))
        if not self.ctx.licence:
            self.box.addWidget(label("This computer is not connected to a company yet.", "caption"))
            return
        state = self.ctx.licence.current()
        details = self.ctx.licence.details()
        ok = state.name == "ACTIVE"
        self.box.addWidget(label(" Active " if ok else f" {state.label or state.name.title()} ", "pillGreen" if ok else ("pillAmber" if state.name in ("DUE_SOON", "GRACE") else "pillRed")), 0, Qt.AlignmentFlag.AlignLeft)
        self.box.addWidget(label(state.message, "caption"))
        if details:
            until = date.fromisoformat(details["paid_until"])
            self.box.addWidget(label(f"Paid until {until:%d %B %Y}", "kpiValue"))
            left = details["days_left"]
            self.box.addWidget(label(f"{left} day(s) left" if left >= 0 else f"{-left} day(s) overdue. The service locks after {details['grace_days']} grace day(s).", "caption"))
            self.more_box.addWidget(label(f"Data is never deleted. If the service is locked, your data stays and can always be exported.", "caption"))
            for key, name in FEATURE_NAMES.items():
                on = details["features"].get(key, True) is not False
                self.more_box.addWidget(label(f"{'Included' if on else 'Switched off'}:  {name}", "itemName"))
        else:
            self.box.addWidget(label("This computer has no licence yet. Connect it to the internet once.", "caption"))
        phone = self.ctx.db.get_setting("support_phone")
        self.box.addWidget(label(f"To pay or ask a question, call or WhatsApp {phone}." if phone else "To pay or ask a question, contact your Labuuh Cargo support person.", "caption"))
        self.box.addWidget(button("Check the server now", self.window.sync_now, "secondary"), 0, Qt.AlignmentFlag.AlignLeft)
        if self.window.user and self.window.user.get("role") in ("owner", "manager") and self.window.management:
            self.box.addWidget(button("Check for updates", lambda: self.window.management.check_updates(), "quiet"))
