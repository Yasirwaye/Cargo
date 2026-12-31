from PySide6.QtWidgets import QLineEdit, QWidget

from database.queries import review
from database.queries.permissions import NotAllowed
from ui.styles.theme_engine import show_error
from ui.tabs.common import fill_table, make_table, selected_id, when
from ui.widgets import button, label, page_layout, panel, row


class ReviewTab(QWidget):
    """Things two computers disagreed about, or steps that skipped the usual order. A manager decides; nothing is lost either way."""

    def __init__(self, ctx, window):
        super().__init__()
        self.ctx, self.window, self.items = ctx, window, []
        layout = page_layout(self)
        frame, box = panel("Waiting for a manager")
        self.summary = label("", "itemName")
        box.addWidget(self.summary)
        self.table = make_table(["When", "What happened"], [150, 900])
        self.table.itemSelectionChanged.connect(self.show_selected)
        box.addWidget(self.table)
        self.text = label("", "itemName")
        self.text.setWordWrap(True)
        box.addWidget(self.text)
        self.note = QLineEdit()
        self.note.setPlaceholderText("Note (optional)")
        box.addWidget(self.note)
        self.keep = button("Keep things as they are", lambda: self.decide("reject"), "secondary")
        self.accept_button = button("Accept the other computer's value / confirm the step", lambda: self.decide("accept"), "primary")
        box.addLayout(row(self.accept_button, self.keep, 1))
        self.message = label("", "hint")
        box.addWidget(self.message)
        layout.addWidget(frame)

    def refresh(self) -> None:
        self.items = review.list_open(self.ctx.db)
        self.summary.setText(f"{len(self.items)} item(s) need a decision." if self.items else "Nothing is waiting for a decision.")
        fill_table(self.table, [[when(i["created_at"]), i["text"]] for i in self.items], ids=[i["id"] for i in self.items])
        self.text.setText("")

    def show_selected(self) -> None:
        item = next((i for i in self.items if i["id"] == selected_id(self.table)), None)
        self.text.setText(item["text"] if item else "")

    def decide(self, decision: str) -> bool:
        item_id = selected_id(self.table)
        if not item_id:
            self.message.setText("Select an item first.")
            return False
        try:
            review.resolve(self.ctx.db, self.window.user["id"], item_id, decision, self.note.text())
        except (ValueError, NotAllowed) as error:
            self.message.setText(str(error))
            return False
        self.message.setText("")
        self.note.clear()
        self.window.data_changed()
        return True
