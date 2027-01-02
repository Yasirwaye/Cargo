from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QDialog, QLineEdit, QVBoxLayout

import config
from sync.http import Offline, Refused
from ui.widgets import button, label, row


class EnrollDialog(QDialog):
    """First run on a new computer: the owner gives you a one-time code. It registers this computer with the company."""

    def __init__(self, ctx, parent=None, prefill: dict = None):
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle("Connect this computer")
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(10)
        layout.addWidget(label("Welcome to Labuuh Cargo", "shop"))
        intro = label("Ask the owner for the server address and a one-time code. This computer needs the internet for this step only.", "caption")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.server = QLineEdit(config.SERVER_URL)
        self.server.setPlaceholderText("Server address (https://...)")
        self.code = QLineEdit()
        self.code.setPlaceholderText("One-time code, like ABCD-EFGH-JKLM")
        self.name = QLineEdit()
        self.name.setPlaceholderText("Name of this computer, for example Counter 1")
        for key, edit in (("server", self.server), ("code", self.code), ("label", self.name)):
            if (prefill or {}).get(key):
                edit.setText(prefill[key])
        self.message = label("", "hint")
        self.message.setWordWrap(True)
        for widget in (self.server, self.code, self.name, self.message):
            layout.addWidget(widget)
        layout.addLayout(row(button("Connect", self.connect_now, "primary")))

    def connect_now(self) -> bool:
        import re
        server, typed = self.server.text().strip(), self.code.text().strip()
        found = re.search(r"\b([A-Za-z0-9]{4}-[A-Za-z0-9]{4}-[A-Za-z0-9]{4})\b", typed)        # whatever was pasted around the code ("NBO: ABCD-...") is ignored
        code = found.group(1).upper() if found else typed
        if not server or not code:
            self.message.setText("Type the server address and the code.")
            return False
        if not found and "-" not in code:
            self.message.setText("The code looks like ABCD-EFGH-JKLM (three groups of four). Type or paste just that.")
            return False
        try:
            self.ctx.db.set_setting("device_label", self.name.text().strip())
            QGuiApplication.setOverrideCursor(__import__("PySide6.QtCore", fromlist=["Qt"]).Qt.CursorShape.WaitCursor)
            try:
                self.ctx.enroll(server, code)
            finally:
                QGuiApplication.restoreOverrideCursor()
        except Refused as error:
            self.message.setText(error.body.get("message", "The code was not accepted."))
            return False
        except (Offline, ValueError) as error:
            self.message.setText(f"Could not reach the server. Check the address and the internet connection. ({error})")
            return False
        self.accept()
        return True
