"""Covers the pages while the licence does not allow normal use. Nothing is ever deleted: the data can always be exported."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QApplication, QFrame, QVBoxLayout, QWidget

from ui.widgets import button, label, row


class LockNotice(QFrame):
    check_requested = Signal()
    export_requested = Signal()

    def __init__(self, machine_id: str, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("hold")
        self.setStyleSheet("QFrame#hold { background-color: rgba(6, 11, 26, 215); }")
        outer = QVBoxLayout(self)
        card = QFrame()
        card.setObjectName("panel")
        card.setFixedWidth(500)
        outer.addWidget(card, 0, Qt.AlignmentFlag.AlignCenter)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(12)
        self.title = label("Service locked", "total")
        self.reason = label("", "itemName")
        self.help = label("", "caption")
        self.answer = label("", "hint")
        for widget in (self.title, self.reason, self.help):
            widget.setWordWrap(True)
            layout.addWidget(widget)
        self.machine = label(f"Machine ID: {machine_id}", "caption")
        layout.addWidget(self.machine)
        self.check_button = button("Check Again", self._check, "secondary")
        layout.addLayout(row(self.check_button, button("Export my data", self.export_requested.emit, "primary")))
        layout.addLayout(row(button("Copy Machine ID", lambda: QApplication.clipboard().setText(machine_id), "quiet"), 1))
        self.answer.setWordWrap(True)
        self.answer.hide()
        layout.addWidget(self.answer)
        self._asked = False

    def _check(self) -> None:
        self._asked = True
        self.answer.setText("Checking...")
        self.answer.show()
        self.check_button.setEnabled(False)
        self.check_requested.emit()

    def show_checked(self, still_locked: bool, online: bool) -> None:
        self.check_button.setEnabled(True)
        if self._asked:
            self.answer.setText(("The payment has not been confirmed yet." if online else "The server could not be reached. Check the internet connection.") if still_locked else "")
            self.answer.setVisible(still_locked)
        self._asked = False

    def set_state(self, state, support_phone: str) -> None:
        self.title.setText("Service locked")
        self.reason.setText(state.message)
        contact = f"\nCall or WhatsApp {support_phone}." if support_phone else ""
        self.help.setText("Your shipments, payments and customers are safe and nothing has been deleted. Everything continues by itself within "
                          "a minute of your payment being confirmed. Keep this computer connected to the internet." + contact +
                          "\nYou can always export your data with the button below.")
