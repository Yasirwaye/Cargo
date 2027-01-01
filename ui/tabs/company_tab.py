from PySide6.QtWidgets import QLineEdit, QPlainTextEdit, QWidget

from database.queries import branding
from database.queries.permissions import NotAllowed
from ui.widgets import button, label, page_layout, panel


class CompanyTab(QWidget):
    """The name, address and phone printed at the top of receipts, invoices and notes, and a line at the bottom."""

    def __init__(self, ctx, window):
        super().__init__()
        self.ctx, self.window = ctx, window
        layout = page_layout(self)
        layout.addWidget(label("These details are printed on every receipt, invoice and delivery note from this branch.", "pageSub"))
        card, box = panel("Branding")
        self.fields = {}
        for key, title, hint in (("display_name", "Company name as printed", "Leave empty to use the registered name"), ("address", "Address", ""), ("phone", "Phone", ""), ("email", "Email", "")):
            edit = QLineEdit()
            edit.setPlaceholderText(hint or title)
            self.fields[key] = edit
            box.addWidget(label(title, "caption"))
            box.addWidget(edit)
        self.footer = QPlainTextEdit()
        self.footer.setPlaceholderText("For example: Thank you for shipping with us")
        self.footer.setMaximumHeight(70)
        box.addWidget(label("Line at the bottom of A4 pages", "caption"))
        box.addWidget(self.footer)
        self.message = label("", "hint")
        box.addWidget(self.message)
        box.addWidget(button("Save details", self.save, "primary"))
        layout.addWidget(card)
        layout.addStretch(1)

    def refresh(self) -> None:
        current = branding.get(self.ctx.db)
        for key, edit in self.fields.items():
            edit.setText(current[key])
        self.footer.setPlainText(current["footer_text"])

    def save(self) -> None:
        try:
            branding.update(self.ctx.db, self.window.user["id"], **{k: e.text() for k, e in self.fields.items()}, footer_text=self.footer.toPlainText())
        except (ValueError, NotAllowed) as error:
            self.message.setText(str(error))
            return
        self.message.setText("Saved. New prints use these details.")
        self.window.data_changed()
