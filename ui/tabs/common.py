from datetime import datetime, timedelta, timezone

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableWidget, QTableWidgetItem

from database.queries.money import format_money

STATUS_NAMES = {"CREATED": "Registered", "RECEIVED": "Received", "PACKED": "Packed", "MANIFESTED": "On manifest", "HANDED_TO_CARRIER": "With carrier",
                "IN_TRANSIT": "In transit", "ON_HOLD": "On hold", "EXCEPTION": "Problem", "DELIVERED": "Delivered", "CANCELLED": "Cancelled", "RETURNED": "Returned", "CLOSED_LOST": "Lost"}
COUNTRIES = ["Somalia", "Kenya", "Uganda", "Tanzania", "Ethiopia", "South Sudan", "Djibouti", "Rwanda", "United Arab Emirates", "Saudi Arabia", "Qatar", "United Kingdom",
             "United States", "Canada", "Germany", "Sweden", "Netherlands", "Australia", "China", "India"]


def when(iso: str) -> str:
    """UTC time from the database -> the branches' local time (East Africa, UTC+3) for people."""
    if not iso:
        return ""
    try:
        return (datetime.strptime(iso[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc) + timedelta(hours=3)).strftime("%d %b %Y, %I:%M %p")
    except ValueError:
        return iso


def clear_layout(layout) -> None:
    """Remove everything from a layout, including widgets that sit inside nested row layouts (they would otherwise stay painted on screen)."""
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget:
            widget.hide()
            widget.setParent(None)
            widget.deleteLater()
        elif item.layout():
            clear_layout(item.layout())


def money(minor, currency) -> str:
    return format_money(int(minor or 0), currency)


def make_table(headers: list, widths: list = None) -> QTableWidget:
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.verticalHeader().hide()
    table.horizontalHeader().setStretchLastSection(True)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    for index, width in enumerate(widths or []):
        table.setColumnWidth(index, width)
    if widths:                                                         # the columns share the whole width of the page (the widths above are only their proportions)
        header = table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        header.setStretchLastSection(False)
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    return table


def fit_height(table: QTableWidget, rows: int) -> None:
    """A small table sized to its rows, with no scroll bars, its columns sharing the width."""
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    height = table.horizontalHeader().height() + 2 + 34 * max(1, rows)
    table.setMinimumHeight(height)
    table.setMaximumHeight(height)
    for r in range(table.rowCount()):
        table.setRowHeight(r, 34)


def fill_table(table: QTableWidget, rows: list, right_aligned: tuple = (), ids: list = None) -> None:
    table.setRowCount(len(rows))
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            item = QTableWidgetItem(str(value))
            if c in right_aligned:
                item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if ids is not None and c == 0:
                item.setData(Qt.ItemDataRole.UserRole, ids[r])
            table.setItem(r, c, item)


def selected_id(table: QTableWidget):
    row = table.currentRow()
    item = table.item(row, 0) if row >= 0 else None
    return item.data(Qt.ItemDataRole.UserRole) if item else None
