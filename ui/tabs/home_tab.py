from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QHeaderView, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from database.queries import dashboard
from ui import icons
from ui.styles.theme_engine import Palette
from ui.tabs.common import STATUS_NAMES, clear_layout, fill_table, make_table, money
from ui.widgets import button, label

GREETING = ((5, "Good morning"), (12, "Good afternoon"), (18, "Good evening"))


class BarChart(QWidget):
    """Shipments registered per day, last seven days. Drawn in the theme's colours."""

    def __init__(self):
        super().__init__()
        self.data = []
        self.setMinimumHeight(170)

    def set_data(self, data: list) -> None:
        self.data = data
        self.update()

    def paintEvent(self, _) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        top = max([n for _, n in self.data] + [1])
        left, bottom, slot = 8, 26, (w - 16) / max(len(self.data), 1)
        p.setPen(QPen(QColor(Palette.BORDER), 1))
        p.drawLine(left, h - bottom, w - 8, h - bottom)
        for i, (day, n) in enumerate(self.data):
            bar_h = (h - bottom - 24) * n / top
            x = left + i * slot + slot * 0.2
            rect = QRectF(x, h - bottom - bar_h, slot * 0.6, bar_h)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(Palette.SEGMENT_ON if i < len(self.data) - 1 else Palette.PRIMARY))
            p.drawRoundedRect(rect, 4, 4)
            p.setPen(QColor(Palette.TEXT_PRIMARY))
            font = QFont("Arial", 9)
            font.setBold(True)
            p.setFont(font)
            p.drawText(QRectF(x - 6, h - bottom - bar_h - 20, slot * 0.6 + 12, 18), Qt.AlignmentFlag.AlignCenter, str(n))
            p.setPen(QColor(Palette.TEXT_MUTED))
            p.setFont(QFont("Arial", 8))
            p.drawText(QRectF(left + i * slot, h - bottom + 4, slot, 18), Qt.AlignmentFlag.AlignCenter, day[8:10] + "/" + day[5:7])


class Kpi(QFrame):
    def __init__(self, title: str, icon: str):
        super().__init__()
        self.setObjectName("kpi")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(4)
        top = QHBoxLayout()
        self.title = label(title, "kpiTitle")
        self.icon = QLabel()
        self.icon.setObjectName("kpiIcon")
        self.icon_name = icon
        top.addWidget(self.title, 1)
        top.addWidget(self.icon)
        layout.addLayout(top)
        self.value = label("", "kpiValue")
        self.sub = label("", "kpiSub")
        self.sub.setWordWrap(True)
        layout.addWidget(self.value)
        layout.addWidget(self.sub)
        layout.addStretch()

    def paint_icon(self) -> None:
        self.icon.setPixmap(icons.pixmap(self.icon_name, Palette.ACCENT, 18))


class HomeTab(QWidget):
    """The first page: what needs doing, the day in numbers, the last week, and one click to start the common jobs."""

    def __init__(self, ctx, window):
        super().__init__()
        self.ctx, self.window = ctx, window
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        scroll.setWidget(body)
        outer.addWidget(scroll)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(4, 4, 8, 16)
        layout.setSpacing(16)
        self.hello = label("", "pageTitle")
        self.sub = label("", "pageSub")
        layout.addWidget(self.hello)
        layout.addWidget(self.sub)
        grid = QGridLayout()
        grid.setSpacing(14)
        self.kpis = {"registered": Kpi("REGISTERED TODAY", "new"), "open": Kpi("OPEN PARCELS", "box"), "owed": Kpi("OWED BY CUSTOMERS", "wallet"), "cash": Kpi("MONEY RECEIVED TODAY", "cash")}
        for n, kpi in enumerate(self.kpis.values()):
            grid.addWidget(kpi, 0, n)
            grid.setColumnStretch(n, 1)
        layout.addLayout(grid)
        columns = QHBoxLayout()
        columns.setSpacing(14)
        left, right = QVBoxLayout(), QVBoxLayout()
        left.setSpacing(14)
        right.setSpacing(14)
        self.attention_frame = QFrame()
        self.attention_frame.setObjectName("panel")
        self.attention = QVBoxLayout(self.attention_frame)
        self.attention.setContentsMargins(16, 12, 16, 12)
        self.attention.setSpacing(0)
        left.addWidget(self.attention_frame)
        recent = QFrame()
        recent.setObjectName("panel")
        box = QVBoxLayout(recent)
        box.setContentsMargins(16, 12, 16, 12)
        box.addWidget(label("Recent shipments", "heading"))
        self.recent = make_table(["Reference", "Customer", "To", "Status", "Balance"], [160, 110, 110, 90, 90])
        self.recent.setAlternatingRowColors(True)
        self.recent.setMinimumHeight(220)
        self.recent.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.recent.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.recent.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.recent.itemDoubleClicked.connect(lambda item: self.open_shipment(item))
        box.addWidget(self.recent)
        box.addWidget(label("Double-click a line to open it.", "caption"))
        left.addWidget(recent, 1)
        chart = QFrame()
        chart.setObjectName("panel")
        box = QVBoxLayout(chart)
        box.setContentsMargins(16, 12, 16, 12)
        box.addWidget(label("Shipments registered, last 7 days", "heading"))
        self.chart = BarChart()
        box.addWidget(self.chart)
        right.addWidget(chart)
        self.actions_frame = QFrame()
        self.actions_frame.setObjectName("panel")
        self.actions = QVBoxLayout(self.actions_frame)
        self.actions.setContentsMargins(16, 12, 16, 14)
        self.actions.setSpacing(8)
        right.addWidget(self.actions_frame, 1)
        columns.addLayout(left, 3)
        columns.addLayout(right, 2)
        layout.addLayout(columns, 1)                                # the two columns take the rest of the page height, to the bottom
        self.recent_ids = []

    def open_shipment(self, item) -> None:
        row = item.row()
        if 0 <= row < len(self.recent_ids):
            self.window.open_shipment(self.recent_ids[row])

    def refresh(self) -> None:
        user = self.window.user or {}
        d = dashboard.summary(self.ctx.db)
        from datetime import datetime
        hour = datetime.now().hour
        greeting = next((g for h, g in reversed(GREETING) if hour >= h), "Good evening")
        name = (user.get("name") or "").split(" ")[0]
        self.hello.setText(f"{greeting}{', ' + name if name else ''}")
        self.sub.setText(f"{self.ctx.branch_name} branch, {d['today']}. Here is where things stand.")
        k = self.kpis
        k["registered"].value.setText(str(d["registered_today"]))
        k["registered"].sub.setText(f"{d['delivered_today']} delivered today")
        k["open"].value.setText(str(sum(d["counts"].values())))
        k["open"].sub.setText(f"{d['counts']['waiting']} to receive, {d['counts']['branch']} at the branch, {d['counts']['carrier']} with the carrier")
        owed = "\n".join(money(v["owed_minor"], c) for c, v in sorted(d["owed"].items())) or "Nothing owed"
        k["owed"].value.setText("")
        k["owed"].value.setText(owed if d["owed"] else "0")
        k["owed"].value.setStyleSheet("font-size: 18px;" if len(d["owed"]) > 1 else "")
        k["owed"].sub.setText(f"on {d['owed_shipments']} shipment(s), each currency on its own")
        got = "\n".join(money(v, c) for c, v in d["received_today"].items()) or "0"
        k["cash"].value.setText(got)
        k["cash"].value.setStyleSheet("font-size: 18px;" if len(d["received_today"]) > 1 else "")
        k["cash"].sub.setText("all payment methods, after reversals")
        for kpi in k.values():
            kpi.paint_icon()
        # needs attention
        clear_layout(self.attention)
        self.attention.addWidget(label("Needs your attention", "heading"))
        if not d["attention"]:
            ok = QHBoxLayout()
            tick = QLabel()
            tick.setPixmap(icons.pixmap("check", Palette.SUCCESS, 20))
            ok.addWidget(tick)
            ok.addWidget(label("All clear. Nothing is waiting for you.", "itemName"), 1)
            self.attention.addSpacing(8)
            self.attention.addLayout(ok)
        for text, count, tab, icon in d["attention"]:
            line = QPushButton(f"   {count}   {text}")
            line.setObjectName("rowLink")
            line.setIcon(icons.icon(icon, Palette.WARNING, 18))
            line.setCursor(Qt.CursorShape.PointingHandCursor)
            line.clicked.connect(lambda _=False, t=tab: self.window.go(t))
            line.setEnabled(tab in self.window.pages or tab == "management")
            self.attention.addWidget(line)
        # recent
        self.recent_ids = [s["id"] for s in d["recent"]]
        fill_table(self.recent, [[s["ref"], s["customer"] or "", s["recipient"] or "", STATUS_NAMES.get(s["status"], s["status"]), money(s["balance"], s["currency"])] for s in d["recent"]], right_aligned=(4,))
        self.chart.set_data(d["last7"])
        # quick actions, only what this role may do
        clear_layout(self.actions)
        self.actions.addWidget(label("Start something", "heading"))
        wanted = (("new_shipment", "New shipment", "primary"), ("operations", "Receive and pack parcels", "secondary"), ("dispatch", "Hand parcels to a carrier", "secondary"),
                  ("day_close", "Count the cash (day closing)", "secondary"), ("reports", "Open reports", "secondary"))
        for tab, text, kind in wanted:
            if tab in self.window.pages:
                self.actions.addWidget(button(text, lambda _=None, t=tab: self.window.go(t), kind))
        self.actions.addStretch(1)
