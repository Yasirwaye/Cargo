from PySide6.QtWidgets import QDialog, QLineEdit

from licensing.accounts import validate_pin
from ui.widgets import button, label, row
from PySide6.QtWidgets import QVBoxLayout


def pin_box(placeholder: str) -> QLineEdit:
    box = QLineEdit()
    box.setEchoMode(QLineEdit.EchoMode.Password)
    box.setMaxLength(4)
    box.setPlaceholderText(placeholder)
    return box


class ChoosePinDialog(QDialog):
    """Choosing a new 4-digit PIN (first sign-in, or after a reset). The PIN is saved on this PC and sent to the others."""

    def __init__(self, accounts, actor_id: str, target_id: str, name: str, parent=None):
        super().__init__(parent)
        self.accounts, self.actor_id, self.target_id = accounts, actor_id, target_id
        self.setWindowTitle("Choose a PIN")
        self.setMinimumWidth(360)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(10)
        layout.addWidget(label(f"{name}, choose your PIN", "heading"))
        layout.addWidget(label("4 digits. Easy ones such as 1111 or 1234 are refused.", "caption"))
        self.first, self.second = pin_box("New PIN"), pin_box("Type it again")
        self.message = label("", "hint")
        layout.addWidget(self.first)
        layout.addWidget(self.second)
        layout.addWidget(self.message)
        layout.addLayout(row(button("Save PIN", self.save, "primary")))

    def save(self) -> bool:
        try:
            if self.first.text() != self.second.text():
                raise ValueError("The two PINs are not the same.")
            validate_pin(self.first.text())
            self.accounts.set_pin(self.actor_id, self.target_id, self.first.text())
        except ValueError as error:
            self.message.setText(str(error))
            return False
        self.accept()
        return True
