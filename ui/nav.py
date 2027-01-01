"""The row of tabs along the top. A QTabWidget that also remembers each page's id (so Home's shortcuts can open a page by name)."""
from PySide6.QtWidgets import QTabWidget, QWidget


class TabWidget(QTabWidget):
    def __init__(self):
        super().__init__()
        self._ids = []
        self.setUsesScrollButtons(True)
        self.setElideMode(self.elideMode().ElideNone)
        self.setDocumentMode(False)

    def addTab(self, widget: QWidget, title: str, tab_id: str = "") -> int:
        self._ids.append(tab_id)
        return super().addTab(widget, title)

    def clear(self) -> None:
        super().clear()
        self._ids = []

    def tabId(self, index: int) -> str:
        return self._ids[index]
