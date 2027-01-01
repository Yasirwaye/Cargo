"""The row of tabs along the top. Related pages share one tab (Warehouse, Money, Settings) so there are few tabs, not fourteen."""
from PySide6.QtWidgets import QTabWidget, QVBoxLayout, QWidget

# (tab id, title on the tab, the pages inside it in the order shown)
GROUPS = (("warehouse", "Warehouse", ("operations", "dispatch")), ("money", "Money", ("balances", "day_close", "reports")),
          ("settings", "Settings", ("staff", "company", "subscription", "review", "management")))


class GroupTab(QWidget):
    """One tab holding several pages, each with its own small title: Balances | Day closing | Reports."""

    def __init__(self):
        super().__init__()
        self.inner = QTabWidget()
        self.inner.setObjectName("subtabs")
        self.pages, self.titles, self.ids = [], [], []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.addWidget(self.inner)
        self.inner.currentChanged.connect(lambda _: self.refresh())

    def add(self, page: QWidget, title: str, page_id: str) -> None:
        self.pages.append(page)
        self.titles.append(title)
        self.ids.append(page_id)
        self.inner.addTab(page, title)

    def show_page(self, page: QWidget) -> None:
        self.inner.setCurrentWidget(page)

    def refresh(self) -> None:
        page = self.inner.currentWidget()
        if page is not None and hasattr(page, "refresh"):
            page.refresh()


class TabWidget(QTabWidget):
    def __init__(self):
        super().__init__()
        self._ids = []
        self.setUsesScrollButtons(True)

    def addTab(self, widget: QWidget, title: str, tab_id: str = "") -> int:
        self._ids.append(tab_id)
        return super().addTab(widget, title)

    def clear(self) -> None:
        super().clear()
        self._ids = []

    def tabId(self, index: int) -> str:
        return self._ids[index]

    def setCurrentWidget(self, widget: QWidget) -> None:
        """Also finds a page that sits inside a group tab and opens both."""
        for index in range(self.count()):
            holder = self.widget(index)
            if holder is widget:
                return super().setCurrentIndex(index)
            if isinstance(holder, GroupTab) and widget in holder.pages:
                super().setCurrentIndex(index)
                holder.show_page(widget)
                return
