"""Print dialog, printing settings and the print history."""
from pathlib import Path

from PySide6.QtWidgets import QCheckBox, QComboBox, QFileDialog, QLineEdit, QPlainTextEdit, QSpinBox

from database.queries import shipments
from printing import render, service
from printing.documents import DEFAULT_TERMS, DOC_TYPES
from ui.dialogs.shipment_dialogs import _Dialog
from ui.tabs.common import fill_table, make_table, selected_id, when
from ui.widgets import button, label, row

PDF = "__pdf__"
EXACT = ""
LABEL_STOCK = ["100x150", "100x100", "101.6x152.4", "100x50", "76x51"]
GROUPS = {"label": "Package and master labels", "consignment_note": "Consignment note (A4)", "receipt": "Receipt (A4)", "invoice": "Invoice (A4)", "manifest": "Manifest (A4)"}


def printer_choices(combo: QComboBox, selected: str = "") -> None:
    combo.clear()
    combo.addItem("Save as a PDF file...", PDF)
    for p in render.list_printers():
        combo.addItem(p["name"] + ("  (default)" if p["default"] else ""), p["name"])
    index = combo.findData(selected)
    combo.setCurrentIndex(index if index >= 0 else 0)


def paper_choices(combo: QComboBox, printer: str, selected: str = "") -> None:
    combo.clear()
    combo.addItem("Exact document size (recommended)", EXACT)
    if printer and printer != PDF:
        for p in next((x["papers"] for x in render.list_printers() if x["name"] == printer), []):
            combo.addItem(p, p)
    index = combo.findData(selected)
    combo.setCurrentIndex(index if index >= 0 else 0)


class PrintDialog(_Dialog):
    """Print or save as PDF. A document printed before is a REPRINT: it needs a reason and is drawn from the saved copy. `job` reprints/retries from the history."""

    def __init__(self, ctx, user, doc_type: str = None, entity_id: str = None, title: str = "", packages: list = None, job: dict = None, parent=None):
        self.ctx, self.user, self.job = ctx, user, job
        self.doc_type, self.entity_id = (job["doc_type"], job["entity_id"]) if job else (doc_type, entity_id)
        self.retrying = bool(job and job["status"] == "failed")
        super().__init__(("Try again: " if self.retrying else "") + (title or DOC_TYPES[self.doc_type]), parent, width=440)
        self.pdf_path = ""                                    # a test can set this to skip the file chooser
        self.result = None
        group = "label" if self.doc_type in ("label", "master_label") else self.doc_type
        remembered = service.settings_for(ctx.db, group)
        self.printer = QComboBox()
        printer_choices(self.printer, remembered["printer"])
        self.paper = QComboBox()
        paper_choices(self.paper, self.printer.currentData(), remembered["paper"])
        self.printer.currentIndexChanged.connect(lambda: paper_choices(self.paper, self.printer.currentData()))
        self.copies = QSpinBox()
        self.copies.setRange(1, 50)
        self.copies.setValue(job["copies"] if job else 1)
        self.layout_.addWidget(label("Send to", "caption"))
        self.layout_.addWidget(self.printer)
        self.layout_.addWidget(label("Paper size (from the printer's own list)", "caption"))
        self.layout_.addWidget(self.paper)
        self.layout_.addLayout(row(label("Copies of each page", "caption"), self.copies, 1))
        self.package_boxes = []
        if self.doc_type == "label" and packages and not job:
            self.layout_.addWidget(label("Which labels", "caption"))
            for p in packages:
                box = QCheckBox(f"{p['package_ref'][-3:]}   {p['weight_g'] / 1000:g} kg   {p['description']}")
                box.setChecked(True)
                box.setProperty("package_id", p["id"])
                self.package_boxes.append(box)
                self.layout_.addWidget(box)
        before = service.printed_before(ctx.db, self.doc_type, self.entity_id)
        self.reason = QLineEdit()
        self.current = QCheckBox("Use the shipment's current details instead of the saved copy")
        self.reprint = bool(before or (job and job["kind"] == "reprint"))
        if self.reprint and not self.retrying:
            last = service.history(ctx.db, self.doc_type, self.entity_id)
            sent = next((j for j in reversed(last) if j["status"] == "sent"), None)
            self.layout_.addWidget(label(f"Printed before{(' on ' + when(sent['created_at'])) if sent else ''}{(' by ' + sent['who']) if sent and sent['who'] else ''}. This will be a REPRINT and is marked on the paper.", "hint"))
            self.reason.setPlaceholderText("Why is it being printed again? (required)")
            self.layout_.addWidget(self.reason)
            if not job:
                self.layout_.addWidget(self.current)
        elif self.retrying:
            self.layout_.addWidget(label(f"The earlier attempt failed: {job['error']}", "hint"))
        self.finish("Print" if not self.retrying else "Try again")

    def destination(self) -> dict:
        printer = self.printer.currentData()
        if printer == PDF:
            path = self.pdf_path or QFileDialog.getSaveFileName(self, "Save PDF", str(Path.home() / f"{self.doc_type}.pdf"), "PDF (*.pdf)")[0]
            if not path:
                raise ValueError("Choose where to save the PDF file.")
            return {"pdf_path": path}
        return {"printer": printer, "paper": self.paper.currentData() or ""}

    def run(self) -> None:
        where = self.destination()
        copies = self.copies.value()
        if self.retrying:
            result = service.retry(self.ctx.db, self.user, self.job["id"], **where)
        elif self.job:
            result = service.reprint_from_history(self.ctx.db, self.user, self.job["id"], self.reason.text(), copies=copies, **where)
        else:
            chosen = [b.property("package_id") for b in self.package_boxes if b.isChecked()]
            if self.package_boxes and not chosen:
                raise ValueError("Tick at least one label.")
            result = service.print_document(self.ctx.db, self.user, self.doc_type, self.entity_id, copies=copies, reason=self.reason.text(), use_saved_copy=not self.current.isChecked(),
                                            package_ids=chosen if self.package_boxes and len(chosen) < len(self.package_boxes) else None, **where)
        self.result = result
        if "printer" in where:
            group = "label" if self.doc_type in ("label", "master_label") else self.doc_type
            service.save_settings(self.ctx.db, group, where["printer"], where["paper"])
        if result["status"] == "failed":
            raise ValueError(result["error"] + "\n\nThis attempt is in the print history; fix the problem and try again.")
        self.ctx.db.set_setting("last_print_status", "ok")


class HistoryDialog(_Dialog):
    def __init__(self, ctx, user, parent=None):
        super().__init__("Print history", parent, width=820)
        self.ctx, self.user = ctx, user
        self.table = make_table(["When", "Document", "Reference", "Type", "Reason", "Result", "By"], [130, 140, 170, 80, 150, 90, 90])
        self.table.setMinimumHeight(300)
        self.layout_.addWidget(self.table)
        self.layout_.addLayout(row(button("Reprint selected...", self.reprint, "secondary"), button("Try the failed print again...", self.retry, "quiet"), 1))
        self.layout_.addWidget(self.message)
        self.layout_.addLayout(row(button("Close", self.accept, "quiet"), 1))
        self.show_jobs()

    def show_jobs(self) -> None:
        self.jobs = service.history(self.ctx.db)
        fill_table(self.table, [[when(j["created_at"]), j["title"], j["entity_ref"], "REPRINT" if j["kind"] == "reprint" else "Original", j["reason"],
                                 "Sent" if j["status"] == "sent" else "FAILED", j["who"] or ""] for j in self.jobs], ids=[j["id"] for j in self.jobs])

    def chosen(self):
        job = next((j for j in self.jobs if j["id"] == selected_id(self.table)), None)
        if not job:
            self.message.setText("Select a line in the table first.")
        return job

    def _open(self, job: dict) -> None:
        full = dict(job)
        dialog = PrintDialog(self.ctx, self.user, job=full, parent=self)
        if dialog.exec():
            self.message.setText("Done.")
        self.show_jobs()

    def reprint(self) -> None:
        job = self.chosen()
        if job:
            self._open({**job, "kind": "reprint", "status": "sent"})

    def retry(self) -> None:
        job = self.chosen()
        if job and job["status"] != "failed":
            self.message.setText("That print did not fail.")
        elif job:
            self._open(job)


class PrintSettingsDialog(_Dialog):
    """Which printer and paper each kind of document uses on THIS computer, the label roll size, the text at the bottom of the consignment note, and test pages."""

    def __init__(self, ctx, user, parent=None):
        super().__init__("Printing settings", parent, width=560)
        self.ctx, self.user = ctx, user
        self.rows = {}
        for group, title in GROUPS.items():
            current = service.settings_for(ctx.db, group)
            printer, paper = QComboBox(), QComboBox()
            printer_choices(printer, current["printer"])
            paper_choices(paper, printer.currentData(), current["paper"])
            printer.currentIndexChanged.connect(lambda _=0, p=printer, q=paper: paper_choices(q, p.currentData()))
            self.rows[group] = (printer, paper)
            self.layout_.addWidget(label(title, "itemName"))
            self.layout_.addLayout(row(printer, paper))
            self.layout_.addLayout(row(button("Print a test page", lambda g=group: self.test(g), "quiet"), 1))
        self.stock = QComboBox()
        self.stock.setEditable(True)
        self.stock.addItems(LABEL_STOCK)
        w, h = service.label_size(ctx.db)
        self.stock.setCurrentText(f"{w:g}x{h:g}")
        self.layout_.addWidget(label("Label roll size in mm (width x height). The label design is scaled to fit it.", "caption"))
        self.layout_.addWidget(self.stock)
        self.terms = QPlainTextEdit(ctx.db.get_setting("print_terms") or DEFAULT_TERMS)
        self.terms.setMaximumHeight(70)
        self.layout_.addWidget(label("Text printed at the bottom of the consignment note", "caption"))
        self.layout_.addWidget(self.terms)
        self.layout_.addWidget(label("Which printers are used is remembered on this computer only.", "caption"))
        self.finish("Save")

    def _size(self) -> tuple:
        try:
            w, h = (float(x) for x in self.stock.currentText().lower().replace(" ", "").split("x"))
        except ValueError:
            raise ValueError("Write the label size like 100x150.") from None
        if not (30 <= w <= 300 and 30 <= h <= 400):
            raise ValueError("That label size is not believable.")
        return w, h

    def test(self, group: str) -> None:
        printer, paper = self.rows[group]
        try:
            page = self._size() if group == "label" else (210.0, 297.0)
        except ValueError as error:
            self.message.setText(str(error))
            return
        where = printer.currentData()
        if where == PDF:
            path = QFileDialog.getSaveFileName(self, "Save test page", str(Path.home() / "test-page.pdf"), "PDF (*.pdf)")[0]
            if not path:
                return
            result = service.print_test_page(self.ctx.db, self.user, pdf_path=path, page_mm=page)
        else:
            result = service.print_test_page(self.ctx.db, self.user, printer=where, paper=paper.currentData() or "", page_mm=page)
        self.message.setText("Test page sent." if result["status"] == "sent" else result["error"])

    def run(self) -> None:
        w, h = self._size()
        for group, (printer, paper) in self.rows.items():
            service.save_settings(self.ctx.db, group, "" if printer.currentData() == PDF else printer.currentData(), paper.currentData() or "")
        self.ctx.db.set_setting("print_label_size", f"{w:g}x{h:g}")
        self.ctx.db.set_setting("print_terms", self.terms.toPlainText().strip() if self.terms.toPlainText().strip() != DEFAULT_TERMS else "")
