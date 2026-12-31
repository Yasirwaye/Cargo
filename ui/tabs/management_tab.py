from datetime import datetime
from pathlib import Path

from PySide6.QtWidgets import QComboBox, QFileDialog, QWidget

import config
from ui.styles.theme_engine import show_error, show_info
from ui.widgets import button, colour, label, page_layout, panel, row


class ManagementTab(QWidget):
    def __init__(self, ctx, window):
        super().__init__()
        self.ctx, self.window = ctx, window
        layout = page_layout(self)
        frame, inner = panel("This computer")
        self.facts = label("", "itemName")
        self.facts.setWordWrap(True)
        inner.addWidget(self.facts)
        layout.addWidget(frame)

        frame, inner = panel("Sharing with the other computers")
        self.sync_text = label("", "itemName")
        inner.addWidget(self.sync_text)
        inner.addLayout(row(button("Sync now", window.sync_now, "secondary"), 1))
        layout.addWidget(frame)

        frame, inner = panel("Backups and your data")
        self.backups = label("", "caption")
        inner.addWidget(self.backups)
        inner.addLayout(row(button("Back up now", self.back_up_now, "secondary"), button("Export all my data...", window.export_data, "secondary"), 1))
        inner.addWidget(label("If this computer is failing, save the changes it has not sent yet to a file, and load that file on the replacement computer.", "caption"))
        inner.addLayout(row(button("Save unsent changes...", self.save_unsent, "secondary"), button("Load unsent changes...", self.load_unsent, "secondary"), 1))
        layout.addWidget(frame)

        self.staff_frame, inner = panel("Staff")
        self.staff = QComboBox()
        inner.addWidget(label("Give a staff member a temporary PIN. They must choose their own at the next sign-in.", "caption"))
        inner.addLayout(row(self.staff, button("Give temporary PIN", self.give_temporary_pin, "secondary"), 1))
        layout.addWidget(self.staff_frame)
        layout.addStretch()
        self.refresh()

    def refresh(self) -> None:
        ctx, user = self.ctx, self.window.user or {}
        state = ctx.licence.current() if ctx.licence else None
        self.facts.setText(f"Company: {ctx.tenant_name}\nBranch: {ctx.branch_name} ({ctx.db.get_setting('branch_code')})\nThis computer: {ctx.machine_id}\n"
                           f"Signed in: {user.get('name', '-')} ({user.get('role', '-')})\nLicence: {state.name if state else '-'}   Version {config.APP_VERSION}")
        result = self.window.last_result
        self.sync_text.setText(self.window.sync_text.text() if result else "Not synced yet")
        found = sorted(ctx.backup_dir.glob("*.db"))[-4:] if ctx.backup_dir.exists() else []
        self.backups.setText("Newest backups:\n" + "\n".join(f"  {p.name}" for p in reversed(found)) if found else "No backups yet.")
        manager = user.get("role") in ("owner", "manager")
        self.staff_frame.setVisible(manager)
        self.staff.clear()
        for person in ctx.accounts.users():
            if person["id"] != user.get("id") and (user.get("role") == "owner" or person["role"] != "owner"):
                self.staff.addItem(f"{person['name']} ({person['role']})", person["id"])

    def back_up_now(self) -> None:
        try:
            path = self.ctx.backup("hourly")
        except Exception as error:  # noqa: BLE001
            show_error(self, "Backup", f"The backup could not be made.\n{error}")
            return
        self.refresh()
        show_info(self, "Backup", f"Saved {path.name}")

    def _passphrase(self, text: str):
        from PySide6.QtWidgets import QInputDialog, QLineEdit
        value, ok = QInputDialog.getText(self, "Passphrase", text, QLineEdit.EchoMode.Password)
        return value if ok else None

    def save_unsent(self) -> None:
        from sync import rescue
        path, _ = QFileDialog.getSaveFileName(self, "Save unsent changes", "unsent-changes.lbcrescue", "Rescue file (*.lbcrescue)")
        passphrase = self._passphrase("Choose a passphrase (at least 8 characters). You will need it to load the file.") if path else None
        if not passphrase:
            return
        try:
            count = rescue.export_unsynced(self.ctx.db, path, passphrase, self.ctx.machine_id)
        except ValueError as error:
            show_error(self, "Save unsent changes", str(error))
            return
        show_info(self, "Saved", f"{count} unsent change(s) were saved to:\n{path}")

    def load_unsent(self) -> None:
        from sync import rescue
        path, _ = QFileDialog.getOpenFileName(self, "Load unsent changes", "", "Rescue file (*.lbcrescue)")
        passphrase = self._passphrase("Type the passphrase that was chosen when the file was saved.") if path else None
        if not passphrase:
            return
        try:
            added = rescue.import_unsynced(self.ctx.db, path, passphrase)
        except ValueError as error:
            show_error(self, "Load unsent changes", str(error))
            return
        show_info(self, "Loaded", f"{added} change(s) were added. They are sent with the next sync.")
        self.window.sync_now()

    def give_temporary_pin(self) -> None:
        target = self.staff.currentData()
        if not target:
            return
        pin = self.ctx.accounts.reset_for(self.window.user["id"], target)
        show_info(self, "Temporary PIN", f"The temporary PIN for {self.staff.currentText()} is {pin}.\n\nTell them privately. They will choose their own at the next sign-in.")
