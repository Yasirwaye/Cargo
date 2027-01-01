"""After a shipment is saved: the person chooses to print the A4 page or close. The form stays as it is until they choose."""
from PySide6.QtWidgets import QDialog, QVBoxLayout

from ui.widgets import button, label, row


class SavedDialog(QDialog):
    def __init__(self, title: str, text: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(420)
        self.wants_print = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        layout.addWidget(label(title, "shop"))
        message = label(text, "itemName")
        message.setWordWrap(True)
        layout.addWidget(message)
        layout.addLayout(row(button("Print A4 page", self.print_it, "primary"), button("Close", self.reject, "secondary"), 1))

    def print_it(self) -> None:
        self.wants_print = True
        self.accept()


def show_saved(parent, title: str, text: str, on_print) -> None:
    """Modal. Returns only when one of the two buttons (or Esc, which is Close) was used; Print calls `on_print` first."""
    dialog = SavedDialog(title, text, parent)
    dialog.exec()
    if dialog.wants_print:
        on_print()
