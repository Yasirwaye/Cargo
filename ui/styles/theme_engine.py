"""The look of the whole app: colours, stylesheet and message boxes."""
from pathlib import Path

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QMessageBox


THEMES = {
    "dark": dict(
        BG_DARK="#0B132B", BG_CARD="#141E38", BG_INPUT="#0D1630", BG_SECONDARY="#1B2747", BG_HOVER="#26345A", BG_SELECTED="#10304A",
        BORDER="#26345A", BORDER_LIGHT="#3E4E7A", BORDER_INPUT="#26345A", TEXT_PRIMARY="#FFFFFF", TEXT_SECONDARY="#94A3B8", TEXT_MUTED="#94A3B8", TEXT_DISABLED="#64748B",
        ACCENT="#00E5FF", ON_ACCENT="#0B132B", PRIMARY="#00E5FF", PRIMARY_TEXT="#0B132B", SEGMENT_ON="#3E4E7A", SEGMENT_ON_TEXT="#FFFFFF",
        SUCCESS="#10B981", WARNING="#F59E0B", DANGER="#F87171", DANGER_FILL="#DC2626",
        SIDEBAR="#0A1024", SIDEBAR_TEXT="#AAB6D0", SIDEBAR_HOVER="#141C38", SIDEBAR_ACTIVE="#1B2750", SIDEBAR_ACCENT="#00E5FF", SIDEBAR_LINE="#1B2750",
        TINT_GREEN="#12372E", TINT_AMBER="#3E3010", TINT_RED="#3F1B22", TINT_BLUE="#12304A", TINT_GREY="#1B2747", ROW_ALT="#101A33"),
    # the "white" theme: a warm off-white page, white cards, dark text, a yellow main button and teal for choices, like a parcel carrier's website
    "light": dict(
        BG_DARK="#FAF9F7", BG_CARD="#FFFFFF", BG_INPUT="#FFFFFF", BG_SECONDARY="#F1EEE9", BG_HOVER="#E7E2DB", BG_SELECTED="#E3F0F1",
        BORDER="#DDD8D0", BORDER_LIGHT="#9A948B", BORDER_INPUT="#8A847C", TEXT_PRIMARY="#1F1A16", TEXT_SECONDARY="#625B53", TEXT_MUTED="#625B53", TEXT_DISABLED="#A29B92",
        ACCENT="#1E6F78", ON_ACCENT="#FFFFFF", PRIMARY="#F5C542", PRIMARY_TEXT="#2A1D0C", SEGMENT_ON="#3A7F86", SEGMENT_ON_TEXT="#FFFFFF",
        SUCCESS="#1E8E5A", WARNING="#A85E00", DANGER="#C62828", DANGER_FILL="#C62828",
        SIDEBAR="#17323A", SIDEBAR_TEXT="#C9DADD", SIDEBAR_HOVER="#1F424C", SIDEBAR_ACTIVE="#285764", SIDEBAR_ACCENT="#F5C542", SIDEBAR_LINE="#2C5260",
        TINT_GREEN="#E3F4EA", TINT_AMBER="#FFF1CC", TINT_RED="#FBE4E4", TINT_BLUE="#E3EEF8", TINT_GREY="#EFEBE5", ROW_ALT="#FBFAF8"),
}


class Palette:
    """The colours in use. `set_theme("dark" | "light")` changes them all at once; call apply_theme(app) afterwards to repaint."""
    name = "dark"


def set_theme(name: str) -> str:
    name = name if name in THEMES else "dark"
    for key, value in THEMES[name].items():
        setattr(Palette, key, value)
    Palette.name = name
    return name


set_theme("dark")


P = Palette
ICONS = (Path(__file__).parent / "icons").as_posix()

def stylesheet() -> str:
    return f"""
QWidget {{ color: {P.TEXT_PRIMARY}; font-family: Arial, Helvetica, sans-serif; font-size: 13px; }}
QMainWindow, QDialog, QMessageBox, QInputDialog {{ background-color: {P.BG_DARK}; }}
QLabel, QCheckBox {{ background: transparent; }}
QToolTip {{ background-color: {P.BG_SECONDARY}; color: {P.TEXT_PRIMARY}; border: 1px solid {P.BORDER_LIGHT}; }}

/* Panels and text */
QFrame#panel {{ background-color: {P.BG_CARD}; border: 1px solid {P.BORDER}; border-radius: 12px; }}
QFrame#card {{ background-color: {P.BG_INPUT}; border: 1px solid {P.BORDER}; border-radius: 10px; }}
QFrame#line {{ background-color: {P.BORDER}; border: none; max-height: 1px; min-height: 1px; }}
QLabel#heading {{ font-size: 17px; font-weight: bold; }}
QLabel#step {{ font-size: 18px; font-weight: bold; }}
QLabel#stepNumber {{ background-color: {P.SEGMENT_ON}; color: {P.SEGMENT_ON_TEXT}; border-radius: 13px; font-weight: bold; min-width: 26px; max-width: 26px; min-height: 26px; max-height: 26px; qproperty-alignment: AlignCenter; }}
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
    background-color: {P.BG_INPUT}; border: 1px solid {P.BORDER_INPUT}; border-radius: 8px; font-size: 14px;
    selection-background-color: {P.ACCENT}; selection-color: {P.ON_ACCENT};
}}
QLineEdit, QSpinBox, QDoubleSpinBox, QDateEdit, QComboBox {{ padding: 0 10px; min-height: 38px; }}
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
    background-color: {P.PRIMARY}; color: {P.PRIMARY_TEXT}; border: 1px solid {P.PRIMARY}; border-radius: 22px;
    min-height: 44px; padding: 0 28px; font-size: 16px;
}}
QPushButton#primary:hover, QPushButton#primary:focus {{ border-color: {P.TEXT_PRIMARY}; }}
QPushButton#primary:disabled {{ background-color: {P.BG_SECONDARY}; color: {P.TEXT_DISABLED}; border-color: {P.BORDER}; }}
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
QPushButton#segment:checked {{ background-color: {P.SEGMENT_ON}; color: {P.SEGMENT_ON_TEXT}; font-weight: bold; }}
QPushButton#chip {{
    background: transparent; border: 1px solid {P.BORDER}; border-radius: 14px; color: {P.TEXT_MUTED};
    min-height: 26px; padding: 0 14px; font-weight: normal; font-size: 12px;
}}
QPushButton#chip:hover, QPushButton#chip:focus {{ border-color: {P.ACCENT}; }}
QPushButton#chip:checked {{ background-color: {P.TEXT_PRIMARY}; color: {P.ON_ACCENT}; border-color: {P.TEXT_PRIMARY}; }}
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

QSplitter::handle {{ background-color: {P.BORDER}; margin: 6px 3px; border-radius: 2px; }}
QSplitter::handle:hover {{ background-color: {P.ACCENT}; }}

/* Sidebar, page header, cards with a number on them, and little coloured pills */
QFrame#sidebar {{ background-color: {P.SIDEBAR}; border: none; }}
QFrame#sidebar QLabel {{ color: {P.SIDEBAR_TEXT}; background: transparent; }}
QLabel#brandName {{ color: #FFFFFF; font-size: 15px; font-weight: bold; }}
QLabel#brandSub {{ color: {P.SIDEBAR_TEXT}; font-size: 11px; }}
QLabel#brandMark {{ background-color: {P.SIDEBAR_ACCENT}; color: {P.SIDEBAR}; border-radius: 10px; font-size: 16px; font-weight: bold; min-width: 40px; max-width: 40px; min-height: 40px; max-height: 40px; qproperty-alignment: AlignCenter; }}
QLabel#navGroup {{ color: {P.SIDEBAR_TEXT}; font-size: 10px; font-weight: bold; letter-spacing: 1px; padding: 10px 14px 2px 14px; }}
QFrame#sidebarLine {{ background-color: {P.SIDEBAR_LINE}; max-height: 1px; min-height: 1px; border: none; }}
QPushButton#nav {{
    background: transparent; color: {P.SIDEBAR_TEXT}; border: none; border-left: 3px solid transparent; border-radius: 0; text-align: left;
    min-height: 38px; padding: 0 14px 0 13px; font-size: 13px; font-weight: normal;
}}
QPushButton#nav:hover {{ background-color: {P.SIDEBAR_HOVER}; color: #FFFFFF; }}
QPushButton#nav:checked {{ background-color: {P.SIDEBAR_ACTIVE}; color: #FFFFFF; border-left: 3px solid {P.SIDEBAR_ACCENT}; font-weight: bold; }}
QPushButton#navFoot {{ background: transparent; color: {P.SIDEBAR_TEXT}; border: none; text-align: left; min-height: 30px; padding: 0 14px; font-weight: normal; font-size: 12px; }}
QPushButton#navFoot:hover {{ color: #FFFFFF; background-color: {P.SIDEBAR_HOVER}; }}
QLabel#avatar {{ background-color: {P.SIDEBAR_ACTIVE}; color: #FFFFFF; border-radius: 16px; font-weight: bold; min-width: 32px; max-width: 32px; min-height: 32px; max-height: 32px; qproperty-alignment: AlignCenter; }}
QLabel#userName {{ color: #FFFFFF; font-weight: bold; font-size: 12px; }}
QLabel#pageTitle {{ font-size: 22px; font-weight: bold; }}
QLabel#pageSub {{ color: {P.TEXT_MUTED}; font-size: 12px; }}
QFrame#kpi {{ background-color: {P.BG_CARD}; border: 1px solid {P.BORDER}; border-radius: 14px; }}
QLabel#kpiTitle {{ color: {P.TEXT_MUTED}; font-size: 12px; font-weight: bold; }}
QLabel#kpiValue {{ font-size: 28px; font-weight: bold; }}
QLabel#kpiSub {{ color: {P.TEXT_MUTED}; font-size: 12px; }}
QLabel#kpiIcon {{ background-color: {P.TINT_BLUE}; border-radius: 18px; min-width: 36px; max-width: 36px; min-height: 36px; max-height: 36px; qproperty-alignment: AlignCenter; }}
QPushButton#rowLink {{ background: transparent; border: none; border-bottom: 1px solid {P.BORDER}; border-radius: 0; text-align: left; min-height: 40px; padding: 0 6px; font-weight: normal; font-size: 13px; }}
QPushButton#rowLink:hover {{ background-color: {P.BG_SECONDARY}; }}
QLabel#pillGreen, QLabel#pillAmber, QLabel#pillRed, QLabel#pillBlue, QLabel#pillGrey {{ border-radius: 9px; padding: 2px 10px; font-size: 11px; font-weight: bold; }}
QLabel#pillGreen {{ background-color: {P.TINT_GREEN}; color: {P.SUCCESS}; }}
QLabel#pillAmber {{ background-color: {P.TINT_AMBER}; color: {P.WARNING}; }}
QLabel#pillRed {{ background-color: {P.TINT_RED}; color: {P.DANGER}; }}
QLabel#pillBlue {{ background-color: {P.TINT_BLUE}; color: {P.ACCENT}; }}
QLabel#pillGrey {{ background-color: {P.TINT_GREY}; color: {P.TEXT_MUTED}; }}
QPushButton#danger {{ background-color: {P.DANGER_FILL}; color: #FFFFFF; border: 1px solid {P.DANGER_FILL}; min-height: 28px; padding: 0 12px; font-size: 12px; }}
QPushButton#danger:hover {{ border-color: {P.TEXT_PRIMARY}; }}
QPushButton#smallAction {{ min-height: 28px; padding: 0 12px; font-size: 12px; border-radius: 6px; }}

/* Tables */
QTableWidget {{
    background: transparent; border: none; gridline-color: transparent; outline: none;
    selection-background-color: {P.BG_SECONDARY}; selection-color: {P.TEXT_PRIMARY};
}}
QTableWidget {{ alternate-background-color: {P.ROW_ALT}; }}
QTableWidget::item {{ border-bottom: 1px solid {P.BORDER}; padding: 0 8px; }}
QTableWidget::item:selected {{ background-color: {P.BG_SELECTED}; color: {P.TEXT_PRIMARY}; }}
QHeaderView {{ background: transparent; border: none; }}
QHeaderView::section {{
    background-color: {P.BG_SECONDARY}; color: {P.TEXT_MUTED}; border: none; border-bottom: 1px solid {P.BORDER_LIGHT};
    padding: 8px 8px; font-size: 11px; font-weight: bold;
}}

/* Scrolling */
QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0px; height: 0px; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0; }}
QScrollBar::handle {{ background-color: {P.BORDER_LIGHT}; border-radius: 5px; min-height: 24px; min-width: 24px; }}
"""


def apply_theme(app, theme: str = None) -> None:
    """The same drawing style on Mac and Windows, whatever the computer's own theme is. `theme` ("dark" or "light") switches the colours first."""
    if theme:
        set_theme(theme)
    app.setStyle("Fusion")
    colors = QPalette()
    for role, color in (
            (QPalette.ColorRole.Window, P.BG_DARK), (QPalette.ColorRole.WindowText, P.TEXT_PRIMARY),
            (QPalette.ColorRole.Base, P.BG_INPUT), (QPalette.ColorRole.AlternateBase, P.BG_CARD),
            (QPalette.ColorRole.Text, P.TEXT_PRIMARY), (QPalette.ColorRole.Button, P.BG_SECONDARY),
            (QPalette.ColorRole.ButtonText, P.TEXT_PRIMARY), (QPalette.ColorRole.Highlight, P.ACCENT),
            (QPalette.ColorRole.HighlightedText, P.ON_ACCENT), (QPalette.ColorRole.PlaceholderText, P.TEXT_DISABLED),
            (QPalette.ColorRole.ToolTipBase, P.BG_SECONDARY), (QPalette.ColorRole.ToolTipText, P.TEXT_PRIMARY)):
        colors.setColor(role, QColor(color))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText, QPalette.ColorRole.WindowText):
        colors.setColor(QPalette.ColorGroup.Disabled, role, QColor(P.TEXT_DISABLED))
    app.setPalette(colors)
    app.setStyleSheet(stylesheet())


def button_style(background: str, text: str = None) -> str:
    """The main button of a window, in the colour that suits what it does."""
    text = text or Palette.PRIMARY_TEXT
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
