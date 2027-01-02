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


def remember_split(split, ctx, name: str, default=(10, 10)) -> None:
    """A movable dividing line: it starts where the design puts it, follows the mouse, and stays where you left it (per computer)."""
    import json
    split.setHandleWidth(9)
    split.setToolTip("Drag the line to give one side more room. It stays where you leave it.")
    saved = ctx.db.get_setting(f"split:{name}")
    split._restore = json.loads(saved) if saved else None
    split.splitterMoved.connect(lambda *_: ctx.db.set_setting(f"split:{name}", json.dumps(split.sizes())))
    split._default = default


def place_split(split) -> None:
    width = max(split.width(), 900)
    sizes = split._restore if split._restore and len(split._restore) == 2 and sum(split._restore) > 0 else [width * split._default[0] // 20, width * split._default[1] // 20]
    split.setSizes(sizes)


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
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)          # references and names are never cut short
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    return table


def fit_height(table: QTableWidget, rows: int) -> None:
    """A small table sized to its rows, with no scroll bars, its columns sharing the width."""
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    table.setWordWrap(False)
    height = table.horizontalHeader().height() + 6 + 44 * max(1, rows)                 # roomy rows: text is never squeezed against the lines
    table.setMinimumHeight(height)
    table.setMaximumHeight(height)
    for r in range(table.rowCount()):
        table.setRowHeight(r, 44)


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
