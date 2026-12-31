from PySide6.QtWidgets import QWidget

from ui.widgets import label, page_layout, panel


class PlaceholderTab(QWidget):
    """A page that is built in a later phase. It says so, instead of pretending."""

    def __init__(self, title: str, phase: str, description: str):
        super().__init__()
        layout = page_layout(self)
        frame, inner = panel(title)
        inner.addWidget(label(description, "itemName"))
        inner.addWidget(label(f"Built in {phase}.", "caption"))
        layout.addWidget(frame)
        layout.addStretch()

    def refresh(self) -> None:
        pass
