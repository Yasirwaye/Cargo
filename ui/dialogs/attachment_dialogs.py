"""Attach a photo, screenshot or document to a shipment, and look at one."""
import os
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import QComboBox, QFileDialog, QLineEdit

from database.queries import attachments
from sync.http import Locked, Offline, Refused
from ui.dialogs.shipment_dialogs import _Dialog
from ui.widgets import button, label, row

FILTER = "Photos, screenshots and PDF files (*.jpg *.jpeg *.png *.bmp *.gif *.webp *.tif *.tiff *.pdf)"


def choose_file(parent) -> str:
    return QFileDialog.getOpenFileName(parent, "Choose a photo, screenshot or PDF", str(Path.home()), FILTER)[0]


class AddAttachmentDialog(_Dialog):
    def __init__(self, ctx, user, shipment: dict, kind: str = "document", parent=None):
        super().__init__(f"Attach a file to {shipment['ref'][-14:]}", parent, width=480)
        self.ctx, self.user, self.shipment = ctx, user, shipment
        self.path = ""                                        # a test can set this to skip the file chooser
        self.shown = label("No file chosen", "caption")
        self.kind = QComboBox()
        for key, name in attachments.KINDS.items():
            self.kind.addItem(name, key)
        self.kind.setCurrentIndex(self.kind.findData(kind))
        self.note = QLineEdit()
        self.note.setPlaceholderText("Note (optional)")
        self.layout_.addWidget(label("A photo is made smaller automatically (it will be about 100-300 KB). PDF files must be under 350 KB.", "caption"))
        self.layout_.addLayout(row(button("Choose a file...", self.browse, "secondary"), self.shown, 1))
        self.layout_.addWidget(self.kind)
        self.layout_.addWidget(self.note)
        self.finish("Attach")

    def browse(self) -> None:
        chosen = choose_file(self)
        if chosen:
            self.path = chosen
            self.shown.setText(Path(chosen).name)

    def run(self) -> None:
        if not self.path:
            raise ValueError("Choose a file first.")
        self.attachment_id = attachments.add(self.ctx.db, self.user["id"], self.shipment["id"], self.path, self.kind.currentData(), self.note.text())


class ViewAttachmentDialog(_Dialog):
    def __init__(self, ctx, attachment: dict, parent=None):
        super().__init__(attachment["filename"], parent, width=560)
        self.ctx, self.attachment = ctx, attachment
        self.view = label("", "caption")
        self.view.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.layout_.addWidget(self.view)
        self.layout_.addWidget(self.message)
        self.layout_.addLayout(row(button("Close", self.accept, "quiet"), 1))
        self.show_file()

    def show_file(self) -> None:
        try:
            mime, data = attachments.data_of(self.ctx.db, self.ctx.api, self.attachment["id"])
        except (Offline, Locked, Refused) as error:
            self.message.setText(f"This file has not reached this computer yet. Connect to the internet and try again. ({error})")
            return
        except ValueError as error:
            self.message.setText(str(error))
            return
        self.data, self.mime = data, mime
        if mime.startswith("image/"):
            pixmap = QPixmap()
            pixmap.loadFromData(data)
            self.pixmap_size = (pixmap.width(), pixmap.height())
            self.view.setPixmap(pixmap.scaled(640, 460, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        else:
            self.view.setText(f"{self.attachment['filename']} is a PDF file ({len(data) // 1000} KB).")
            self.layout_.insertLayout(2, row(button("Open it", self.open_pdf, "secondary"), 1))

    def open_pdf(self) -> None:
        target = Path(tempfile.mkdtemp(prefix="lbc_")) / self.attachment["filename"]
        target.write_bytes(self.data)
        if sys.platform == "win32":
            os.startfile(target)  # noqa: S606
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))
