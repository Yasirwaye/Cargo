from pathlib import Path

from PySide6.QtWidgets import QComboBox, QFileDialog, QLineEdit, QTableWidgetItem, QWidget
from PySide6.QtCore import Qt

from database.queries import rates, reports
from database.queries.permissions import NotAllowed
from ui.styles.theme_engine import show_error, show_info
from ui.tabs.common import make_table
from ui.widgets import button, label, page_layout, row


class ReportsTab(QWidget):
    """The seven reports. Pick one, pick the days, read it, and save it as a spreadsheet (CSV) file."""

    def __init__(self, ctx, window):
        super().__init__()
        self.ctx, self.window, self.report = ctx, window, None
        self.csv_path = ""                                   # a test can set this to skip the file chooser
        layout = page_layout(self)
        self.which = QComboBox()
        self.which.setMinimumWidth(300)
        self.group = QComboBox()
        for key, name in (("status", "by status"), ("carrier", "by carrier"), ("destination", "by destination")):
            self.group.addItem(name, key)
        today = rates.business_date()
        self.start, self.end = QLineEdit(today), QLineEdit(today)
        self.start.setMaximumWidth(120)
        self.end.setMaximumWidth(120)
        self.from_label, self.to_label = label("From", "caption"), label("to", "caption")
        layout.addLayout(row(self.which, self.group, self.from_label, self.start, self.to_label, self.end, button("Show", self.show_report, "secondary"), button("Export CSV...", self.export, "quiet"), 1))
        self.message = label("", "hint")
        self.note = label("", "caption")
        self.note.setWordWrap(True)
        self.table = make_table([])
        layout.addWidget(self.message)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.note)
        self.which.currentIndexChanged.connect(self._toggle)
        self.loaded = False

    def refresh(self) -> None:
        role = (self.window.user or {}).get("role")
        keep = self.which.currentData()
        self.which.blockSignals(True)
        self.which.clear()
        for key in reports.allowed(role):
            self.which.addItem(reports.REPORTS[key], key)
        index = self.which.findData(keep)
        self.which.setCurrentIndex(index if index >= 0 else 0)
        self.which.blockSignals(False)
        self._toggle()
        self.show_report()

    def _toggle(self) -> None:
        key = self.which.currentData()
        self.group.setVisible(key == "shipments_breakdown")
        ranged = key in ("shipments_breakdown", "revenue_and_cash", "cash_reconciliation", "staff_activity")
        self.end.setVisible(ranged)
        self.to_label.setVisible(ranged)
        self.start.setVisible(key != "outstanding")
        self.from_label.setVisible(key != "outstanding")
        self.from_label.setText("From" if ranged else "Day")

    def show_report(self) -> None:
        key = self.which.currentData()
        if not key:
            self.message.setText("Your role has no reports.")
            return
        try:
            self.report = reports.run(self.ctx.db, self.window.user["id"], key, day=self.start.text().strip(), start=self.start.text().strip(), end=self.end.text().strip() or self.start.text().strip(),
                                      group_by=self.group.currentData())
        except (ValueError, NotAllowed) as error:
            self.message.setText(str(error))
            return
        self.message.setText("")
        r = self.report
        self.table.clear()
        self.table.setColumnCount(len(r.columns))
        self.table.setHorizontalHeaderLabels([name for name, _ in r.columns])
        self.table.setRowCount(len(r.rows))
        for i, data in enumerate(r.rows):
            total = str(data[0]).startswith("TOTAL")
            for c, (_, kind) in enumerate(r.columns):
                item = QTableWidgetItem(r.cell(data, c))
                if kind.startswith("money") or kind in ("int", "kg"):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if total:
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                self.table.setItem(i, c, item)
        self.table.resizeColumnsToContents()
        self.note.setText((r.note + "   " if r.note else "") + f"{len(r.rows)} line(s).")

    def export(self) -> None:
        if not self.report:
            return
        path = self.csv_path or QFileDialog.getSaveFileName(self, "Save report", str(Path.home() / f"{self.report.key}.csv"), "Spreadsheet (*.csv)")[0]
        if not path:
            return
        try:
            count = reports.to_csv(self.report, path)
        except OSError as error:
            show_error(self, "Export", f"The file could not be written: {error}")
            return
        show_info(self, "Exported", f"{count} line(s) were saved to:\n{path}\n\nOpen it with Excel or Google Sheets.")
