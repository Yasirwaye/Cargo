from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QVBoxLayout

from licensing import remember

from ui.dialogs.pin_dialogs import ChoosePinDialog, pin_box
from ui.widgets import button, label, row


class SignInDialog(QDialog):
    """Who is using the app? A name and a personal PIN, checked on this PC (works offline)."""

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx, self.user = ctx, None
        self.setWindowTitle("Sign in")
        self.setMinimumWidth(380)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(10)
        layout.addWidget(label(ctx.tenant_name or "Labuuh Cargo", "shop"))
        layout.addWidget(label(f"{ctx.branch_name}: who is working?", "caption"))
        self.names = QComboBox()
        self.pin = pin_box("PIN")
        self.pin.returnPressed.connect(self.attempt)
        self.message = label("", "hint")
        self.message.setWordWrap(True)
        self.keep = QCheckBox("Keep me signed in on this computer (12 hours)")
        self.keep.setToolTip("Next time the program opens you go straight in. Signing out turns this off. Do not use it on a shared computer.")
        layout.addWidget(self.names)
        layout.addWidget(self.pin)
        layout.addWidget(self.keep)
        layout.addWidget(self.message)
        layout.addLayout(row(button("Sign in", self.attempt, "primary")))
        layout.addLayout(row(button("Reload staff list", self.reload, "quiet"), 1))
        self.populate()

    def populate(self) -> None:
        self.people = self.ctx.accounts.users()
        self.names.clear()
        for person in self.people:
            self.names.addItem(f"{person['name']} ({person['role']})", person["id"])
        self.message.setText("" if self.people else "The staff list has not arrived yet. Connect this computer to the internet and press Reload staff list.")

    def reload(self) -> None:
        """Fetch the staff list from the server (a new computer has none until its first sync)."""
        from sync.cycle import run_cycle
        result = run_cycle(self.ctx)
        self.populate()
        if not self.people:
            self.message.setText("Still no staff list. " + (result.error or "Ask the owner to add you as a staff member."))

    def attempt(self) -> bool:
        user_id = self.names.currentData()
        if not user_id:
            return False
        result = self.ctx.accounts.sign_in(user_id, self.pin.text())
        person = next(p for p in self.people if p["id"] == user_id)
        if result == "must_change":
            dialog = ChoosePinDialog(self.ctx.accounts, user_id, user_id, person["name"], self)
            if not dialog.exec():
                self.message.setText("You need to choose a PIN to continue.")
                return False
            result = "ok"
        if result == "ok":
            self.user = person
            remember.remember(self.ctx.db, user_id, self.ctx.clock) if self.keep.isChecked() else remember.forget(self.ctx.db)
            self.accept()
            return True
        self.pin.clear()
        self.message.setText({"wrong": "That PIN is not right.",
                              "locked": f"Too many wrong tries. Wait {self.ctx.accounts.lockout_remaining(user_id)} seconds.",
                              "unknown": "This account is switched off.",
                              "offline_expired": "This computer has not been connected to the internet for more than 7 days. Connect it and press Reload staff list, then sign in."}[result])
        return False
