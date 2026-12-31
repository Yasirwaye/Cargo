"""The look of the whole app: colours, stylesheet and message boxes."""
from pathlib import Path

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QMessageBox


class Palette:
    BG_DARK = "#0B132B"          # window
    BG_CARD = "#141E38"          # panels
    BG_INPUT = "#0D1630"         # boxes to type in, tiles
    BG_SECONDARY = "#1B2747"     # ordinary buttons
    BG_HOVER = "#26345A"
    BG_SELECTED = "#10304A"
    BORDER = "#26345A"
    BORDER_LIGHT = "#3E4E7A"
    TEXT_PRIMARY = "#FFFFFF"
    TEXT_SECONDARY = "#94A3B8"
    TEXT_MUTED = "#94A3B8"
    TEXT_DISABLED = "#64748B"
    ACCENT = "#00E5FF"
    SUCCESS = "#10B981"
    WARNING = "#F59E0B"
    DANGER = "#F87171"
    DANGER_FILL = "#DC2626"      # behind white text


P = Palette
ICONS = (Path(__file__).parent / "icons").as_posix()

THEME_STYLESHEET = f"""
QWidget {{ color: {P.TEXT_PRIMARY}; font-family: Arial, Helvetica, sans-serif; font-size: 13px; }}
QMainWindow, QDialog, QMessageBox, QInputDialog {{ background-color: {P.BG_DARK}; }}
QLabel, QCheckBox {{ background: transparent; }}
QToolTip {{ background-color: {P.BG_SECONDARY}; color: {P.TEXT_PRIMARY}; border: 1px solid {P.BORDER_LIGHT}; }}

/* Panels and text */
QFrame#panel {{ background-color: {P.BG_CARD}; border: 1px solid {P.BORDER}; border-radius: 12px; }}
QFrame#card {{ background-color: {P.BG_INPUT}; border: 1px solid {P.BORDER}; border-radius: 10px; }}
QFrame#line {{ background-color: {P.BORDER}; border: none; max-height: 1px; min-height: 1px; }}
QLabel#heading {{ font-size: 16px; font-weight: bold; }}
QLabel#caption {{ color: {P.TEXT_MUTED}; font-size: 12px; }}
QLabel#hint {{ color: {P.WARNING}; font-size: 12px; }}
QLabel#tag {{ color: {P.ACCENT}; font-size: 15px; font-weight: bold; }}
QLabel#total {{ font-size: 26px; font-weight: bold; }}
QLabel#amount {{ font-size: 14px; font-weight: bold; }}
QLabel#itemName {{ font-size: 14px; }}
QLabel#figure {{ font-size: 20px; font-weight: bold; }}
QLabel#shop {{ font-size: 19px; font-weight: bold; }}

/* Navigation */
QTabWidget::pane {{ border: none; }}
QTabWidget::tab-bar {{ alignment: left; }}
QTabBar {{ qproperty-drawBase: 0; }}
QTabBar::tab {{
    background: transparent; color: {P.TEXT_MUTED}; border: none; border-bottom: 3px solid transparent;
    padding: 8px 4px; margin: 0 20px 0 0; font-size: 14px; font-weight: bold;
}}
QTabBar::tab:first {{ margin-left: 10px; }}
QTabBar::tab:selected {{ color: {P.TEXT_PRIMARY}; border-bottom-color: {P.ACCENT}; }}
QTabBar::tab:hover:!selected {{ color: {P.TEXT_PRIMARY}; }}
QStatusBar {{ color: {P.TEXT_MUTED}; }}
QStatusBar::item {{ border: none; }}

/* Boxes to type in */
QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox, QDateEdit, QComboBox {{
    background-color: {P.BG_INPUT}; border: 1px solid {P.BORDER}; border-radius: 8px; font-size: 14px;
    selection-background-color: {P.ACCENT}; selection-color: {P.BG_DARK};
}}
QLineEdit, QSpinBox, QDoubleSpinBox, QDateEdit, QComboBox {{ padding: 0 10px; min-height: 34px; }}
QTextEdit, QPlainTextEdit {{ padding: 8px; }}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QDateEdit:focus,
QComboBox:focus {{ border-color: {P.ACCENT}; }}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QDateEdit:disabled, QComboBox:disabled {{
    color: {P.TEXT_DISABLED};
}}
QComboBox QLineEdit {{ border: none; padding: 0; min-height: 30px; background: transparent; }}
QComboBox QAbstractItemView, QListView {{
    background-color: {P.BG_SECONDARY}; border: 1px solid {P.BORDER_LIGHT}; outline: none;
    selection-background-color: {P.BORDER_LIGHT}; selection-color: {P.TEXT_PRIMARY};
}}

QComboBox::drop-down, QDateEdit::drop-down {{ border: none; background: transparent; width: 28px; }}
QComboBox::down-arrow, QDateEdit::down-arrow {{ image: url("{ICONS}/chevron.svg"); width: 12px; height: 12px; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{
    width: 16px; height: 16px; border: 1px solid {P.TEXT_DISABLED}; border-radius: 4px; background-color: {P.BG_INPUT};
}}
QCheckBox::indicator:hover {{ border-color: {P.ACCENT}; }}
QCheckBox:focus {{ color: {P.ACCENT}; }}
QCheckBox::indicator:checked {{
    background-color: {P.ACCENT}; border-color: {P.ACCENT}; image: url("{ICONS}/check.svg");
}}
QMessageBox {{
    messagebox-question-icon: url("{ICONS}/question.svg"); messagebox-information-icon: url("{ICONS}/info.svg");
    messagebox-critical-icon: url("{ICONS}/error.svg"); messagebox-text-interaction-flags: 5;
}}
QMessageBox QLabel {{ font-size: 14px; }}
QMessageBox QPushButton {{ min-width: 70px; }}

/* Buttons. An ordinary button needs no name. */
QPushButton {{
    background-color: {P.BG_SECONDARY}; border: 1px solid {P.BORDER}; border-radius: 8px;
    min-height: 34px; padding: 0 16px; font-weight: bold;
}}
QPushButton:hover {{ background-color: {P.BG_HOVER}; }}
QPushButton:focus {{ border-color: {P.ACCENT}; }}
QPushButton:disabled {{ background-color: transparent; color: {P.TEXT_DISABLED}; }}
QPushButton#primary {{
    background-color: {P.ACCENT}; color: {P.BG_DARK}; border: 1px solid {P.ACCENT}; border-radius: 10px;
    min-height: 42px; padding: 0; font-size: 16px;
}}
QPushButton#primary:hover, QPushButton#primary:focus {{ border-color: {P.TEXT_PRIMARY}; }}
QPushButton#secondary {{
    background: transparent; color: {P.ACCENT}; border: 1px solid {P.ACCENT}; min-height: 34px; font-size: 14px;
}}
QPushButton#secondary:hover, QPushButton#secondary:focus {{ background-color: {P.BG_SELECTED}; }}
QPushButton#secondary:disabled {{ color: {P.TEXT_DISABLED}; border-color: {P.BORDER}; }}
QPushButton#quiet {{
    background: transparent; border: 1px solid transparent; border-radius: 6px; color: {P.TEXT_MUTED};
    min-height: 24px; padding: 0 10px; font-weight: normal;
}}
QPushButton#quiet:hover, QPushButton#quiet:focus {{ color: {P.TEXT_PRIMARY}; border-color: {P.BORDER_LIGHT}; }}
QPushButton#small, QPushButton#smallAccent {{
    min-height: 26px; padding: 0 12px; border-radius: 6px; font-size: 12px; background: transparent;
}}
QPushButton#small {{ border-color: {P.BORDER_LIGHT}; font-weight: normal; }}
QPushButton#smallAccent {{ border-color: {P.ACCENT}; color: {P.ACCENT}; }}
QPushButton#small:hover {{ background-color: {P.BG_HOVER}; }}
QPushButton#smallAccent:hover, QPushButton#smallAccent:focus {{ background-color: {P.BG_SELECTED}; }}

/* Side-by-side choices, filters and service tiles */
QFrame#segments {{ background-color: {P.BG_INPUT}; border: 1px solid {P.BORDER}; border-radius: 8px; }}
QPushButton#segment {{
    background: transparent; border: 1px solid transparent; border-radius: 6px; color: {P.TEXT_MUTED};
    min-height: 26px; padding: 0 12px; font-weight: normal;
}}
QPushButton#segment:hover {{ color: {P.TEXT_PRIMARY}; }}
QPushButton#segment:focus {{ border-color: {P.ACCENT}; }}
QPushButton#segment:checked {{ background-color: {P.BORDER_LIGHT}; color: {P.TEXT_PRIMARY}; font-weight: bold; }}
QPushButton#chip {{
    background: transparent; border: 1px solid {P.BORDER}; border-radius: 14px; color: {P.TEXT_MUTED};
    min-height: 26px; padding: 0 14px; font-weight: normal; font-size: 12px;
}}
QPushButton#chip:hover, QPushButton#chip:focus {{ border-color: {P.ACCENT}; }}
QPushButton#chip:checked {{ background-color: {P.TEXT_PRIMARY}; color: {P.BG_DARK}; border-color: {P.TEXT_PRIMARY}; }}
QPushButton#chip:disabled {{ color: {P.TEXT_DISABLED}; background: transparent; border-color: {P.BORDER}; }}
QPushButton#tile {{
    background-color: {P.BG_INPUT}; border: 1px solid {P.BORDER}; border-radius: 10px; padding: 0; min-height: 70px;
}}
QPushButton#tile:hover {{ border-color: {P.BORDER_LIGHT}; background-color: {P.BG_SECONDARY}; }}
QPushButton#tile:focus {{ border-color: {P.TEXT_PRIMARY}; }}
QPushButton#tile:checked {{ border: 2px solid {P.ACCENT}; background-color: {P.BG_SELECTED}; }}
QPushButton#tile:disabled {{ background-color: {P.BG_INPUT}; border: 1px solid {P.BORDER}; }}
QLabel#tilePrice {{ color: {P.ACCENT}; font-weight: bold; }}
QLabel#tileName:disabled, QLabel#tilePrice:disabled {{ color: {P.TEXT_DISABLED}; }}

/* Tables */
QTableWidget {{
    background: transparent; border: none; gridline-color: transparent; outline: none;
    selection-background-color: {P.BG_SECONDARY}; selection-color: {P.TEXT_PRIMARY};
}}
QTableWidget::item {{ border-bottom: 1px solid {P.BORDER}; padding: 0 8px; }}
QHeaderView {{ background: transparent; border: none; }}
QHeaderView::section {{
    background: transparent; color: {P.TEXT_MUTED}; border: none; border-bottom: 1px solid {P.BORDER_LIGHT};
    padding: 6px 8px; font-size: 12px; font-weight: normal;
}}

/* Scrolling */
QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0px; height: 0px; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0; }}
QScrollBar::handle {{ background-color: {P.BORDER_LIGHT}; border-radius: 5px; min-height: 24px; min-width: 24px; }}
"""


def apply_theme(app) -> None:
    """The same drawing style and dark colours on Mac and Windows, whatever the computer's own theme is."""
    app.setStyle("Fusion")
    colors = QPalette()
    for role, color in (
            (QPalette.ColorRole.Window, P.BG_DARK), (QPalette.ColorRole.WindowText, P.TEXT_PRIMARY),
            (QPalette.ColorRole.Base, P.BG_INPUT), (QPalette.ColorRole.AlternateBase, P.BG_CARD),
            (QPalette.ColorRole.Text, P.TEXT_PRIMARY), (QPalette.ColorRole.Button, P.BG_SECONDARY),
            (QPalette.ColorRole.ButtonText, P.TEXT_PRIMARY), (QPalette.ColorRole.Highlight, P.ACCENT),
            (QPalette.ColorRole.HighlightedText, P.BG_DARK), (QPalette.ColorRole.PlaceholderText, P.TEXT_DISABLED),
            (QPalette.ColorRole.ToolTipBase, P.BG_SECONDARY), (QPalette.ColorRole.ToolTipText, P.TEXT_PRIMARY)):
        colors.setColor(role, QColor(color))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText, QPalette.ColorRole.WindowText):
        colors.setColor(QPalette.ColorGroup.Disabled, role, QColor(P.TEXT_DISABLED))
    app.setPalette(colors)
    app.setStyleSheet(THEME_STYLESHEET)


def button_style(background: str, text: str = Palette.BG_DARK) -> str:
    """The main button of a window, in the colour that suits what it does."""
    return (
        f"QPushButton {{ background-color: {background}; color: {text}; border: 1px solid {background}; }}"
        f"QPushButton:hover, QPushButton:focus {{ border-color: {Palette.TEXT_PRIMARY}; }}"
        f"QPushButton:disabled {{ background-color: transparent; color: {Palette.TEXT_DISABLED};"
        f" border-color: {Palette.BORDER}; }}"
    )


def show_info(parent, title: str, text: str) -> None:
    QMessageBox.information(parent, title, text)


def show_error(parent, title: str, text: str) -> None:
    QMessageBox.critical(parent, title, text)


def ask(parent, title: str, text: str) -> bool:
    yes, no = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No
    return QMessageBox.question(parent, title, text, yes | no, no) == yes
