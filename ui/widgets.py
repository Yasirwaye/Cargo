"""Building blocks shared by every page (same style as Laundry POS)."""
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ui.styles.theme_engine import Palette

PAGE_MARGIN, GAP = 10, 12
def label(text: str, kind: str = "") -> QLabel:
    widget = QLabel(text)
    if kind:
        widget.setObjectName(kind)
    if kind in ("caption", "hint") and len(text) > 60:          # a long sentence wraps instead of running off the edge of a dialog
        widget.setWordWrap(True)
    return widget


def divider() -> QFrame:
    widget = QFrame()
    widget.setObjectName("line")
    return widget


def button(text: str, handler, kind: str = "") -> QPushButton:
    widget = QPushButton(text)
    if kind:
        widget.setObjectName(kind)
    widget.setAutoDefault(False)
    widget.clicked.connect(lambda: handler())
    return widget


def panel(title: str = "") -> tuple:
    frame = QFrame()
    frame.setObjectName("panel")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(16, 12, 16, 14)
    layout.setSpacing(10)
    if title:
        layout.addWidget(label(title, "heading"))
    return frame, layout


def page_layout(page: QWidget) -> QVBoxLayout:
    layout = QVBoxLayout(page)
    layout.setContentsMargins(PAGE_MARGIN, PAGE_MARGIN, PAGE_MARGIN, PAGE_MARGIN)
    layout.setSpacing(GAP)
    return layout


def colour(widget: QLabel, name: str) -> None:
    table = {"SUCCESS": Palette.SUCCESS, "WARNING": Palette.WARNING, "WARNING_SOFT": "#E0A800" if Palette.name == "light" else "#FCD34D", "DANGER": Palette.DANGER,
             "TEXT_MUTED": Palette.TEXT_MUTED, "ACCENT": Palette.ACCENT}
    widget.setStyleSheet(f"color: {table.get(name, Palette.TEXT_MUTED)}; font-weight: bold;")


def row(*widgets) -> QHBoxLayout:
    layout = QHBoxLayout()
    for item in widgets:
        layout.addWidget(item) if not isinstance(item, int) else layout.addStretch(item)
    return layout
