from datetime import datetime
from pathlib import Path

from PySide6.QtWidgets import QComboBox, QFileDialog, QGridLayout, QLineEdit, QScrollArea, QVBoxLayout, QWidget

import config
from database.queries import payments, rates
from database.queries.permissions import NotAllowed
from sync import problems
from ui.dialogs.list_dialogs import ListsDialog, SwapDialog
from ui.dialogs.management_dialogs import ActivityDialog, BranchDialog, ComputersDialog, RestoreDialog, StaffDialog, ViewersDialog
from ui.dialogs.print_dialogs import HistoryDialog, PrintSettingsDialog
from ui.styles.theme_engine import show_error, show_info
from ui.tabs.common import money, when
from ui.widgets import button, colour, label, page_layout, panel, row


class ManagementTab(QWidget):
    def __init__(self, ctx, window):
        super().__init__()
        self.ctx, self.window = ctx, window
        outer = QVBoxLayout(self)                      # the page has grown past one screen: it scrolls
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        body = QWidget()
        scroll.setWidget(body)
        outer.addWidget(scroll)
        layout = page_layout(body)
        grid = QGridLayout()
        grid.setSpacing(14)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)
        left, right = QVBoxLayout(), QVBoxLayout()
        left.setSpacing(14)
        right.setSpacing(14)
        grid.addLayout(left, 0, 0)
        grid.addLayout(right, 0, 1)
        # everyday things, two columns so a laptop screen is used
        frame, inner = panel("Sharing with the other computers")
        self.sync_text = label("", "itemName")
        inner.addWidget(self.sync_text)
        inner.addLayout(row(button("Sync now", window.sync_now, "secondary"), 1))
        left.addWidget(frame)

        self.rate_frame, inner = panel("Exchange rate (USD to KES)")
        self.rate_text = label("", "itemName")
        self.rate_edit = QLineEdit()
        self.rate_edit.setPlaceholderText("Today's rate, for example 129.5")
        self.rate_message = label("", "hint")
        inner.addWidget(self.rate_text)
        inner.addLayout(row(self.rate_edit, button("Save rate", self.save_rate, "secondary")))
        inner.addWidget(self.rate_message)
        inner.addWidget(label("Set it each morning. Every computer uses it when a customer pays in the other currency.", "caption"))
        left.addWidget(self.rate_frame)

        self.print_frame, inner = panel("Printing")
        inner.addLayout(row(button("Printing settings...", self.print_settings, "secondary"), button("Print history...", self.print_history, "quiet"), 1))
        left.addWidget(self.print_frame)

        frame, inner = panel("Backups and your data")
        self.backups = label("", "caption")
        inner.addWidget(self.backups)
        inner.addLayout(row(button("Back up now", self.back_up_now, "secondary"), button("Export all my data...", window.export_data, "secondary"), 1))
        right.addWidget(frame)

        self.lists_frame, inner = panel("Lists and phone access")
        inner.addLayout(row(button("Edit carriers, goods and payment methods...", self.edit_lists, "secondary")))
        inner.addLayout(row(button("Phone viewers...", self.viewers_dialog, "secondary"), button("Activity log...", self.activity, "quiet"), 1))
        right.addWidget(self.lists_frame)

        self.swap_frame, inner = panel("Cash exchanges")
        self.swap_text = label("", "caption")
        self.swap_text.setWordWrap(True)
        inner.addWidget(self.swap_text)
        inner.addLayout(row(button("Record a currency swap...", self.record_swap, "secondary"), 1))
        right.addWidget(self.swap_frame)

        self.refused_frame, inner = panel("Changes that could not be saved")
        self.refused_text = label("", "caption")
        self.refused_text.setWordWrap(True)
        inner.addWidget(self.refused_text)
        inner.addLayout(row(button("I have read this: clear the list", self.clear_refused, "quiet"), 1))
        layout.addWidget(self.refused_frame)
        left.addStretch(1)
        right.addStretch(1)

        # tools for a repair or when support asks: folded away
        self.advanced_button = button("Show advanced tools", self.toggle_advanced, "quiet")
        layout.addLayout(row(self.advanced_button, 1))
        self.advanced = QWidget()
        adv = QVBoxLayout(self.advanced)
        adv.setContentsMargins(0, 0, 0, 0)
        adv.setSpacing(14)
        frame, inner = panel("Advanced: only when support asks, or after a computer failed")
        inner.addLayout(row(button("Computers at this branch...", self.computers, "secondary"), button("Check for updates", self.check_updates, "secondary"), 1))
        inner.addWidget(label("If this computer is failing, save the changes it has not sent yet to a file, and load that file on the replacement computer.", "caption"))
        inner.addLayout(row(button("Save unsent changes...", self.save_unsent, "secondary"), button("Load unsent changes...", self.load_unsent, "secondary"), button("Restore a backup...", self.restore, "quiet"),
                            button("Re-send all my data to the server...", self.reseed, "quiet"), 1))
        self.people_frame = frame                      # (kept for the tests that look for the old boxes)
        self.staff_frame, staff_inner = panel("Temporary password")
        self.staff = QComboBox()
        staff_inner.addLayout(row(self.staff, button("Give temporary password", self.give_temporary_pin, "secondary"), 1))
        inner.addWidget(self.staff_frame)
        self.facts = label("", "caption")
        self.facts.setWordWrap(True)
        inner.addWidget(self.facts)
        adv.addWidget(frame)
        self.advanced.hide()
        layout.addWidget(self.advanced)
        layout.addStretch()
        self.refresh()

    def toggle_advanced(self) -> None:
        show = self.advanced.isHidden()
        self.advanced.setVisible(show)
        self.advanced_button.setText("Hide advanced tools" if show else "Show advanced tools")

    def refresh(self) -> None:
        ctx, user = self.ctx, self.window.user or {}
        state = ctx.licence.current() if ctx.licence else None
        self.facts.setText(f"Company: {ctx.tenant_name}\nBranch: {ctx.branch_name} ({ctx.db.get_setting('branch_code')})\nThis computer: {ctx.machine_id}\n"
                           f"Signed in: {user.get('name', '-')} ({user.get('role', '-')})\nLicence: {state.name if state else '-'}   Version {config.APP_VERSION}")
        result = self.window.last_result
        self.sync_text.setText(self.window.sync_text.text() if result else "Not synced yet")
        found = sorted(ctx.backup_dir.glob("*.db"))[-4:] if ctx.backup_dir.exists() else []
        self.backups.setText("Newest backups:\n" + "\n".join(f"  {p.name}" for p in reversed(found)) if found else "No backups yet.")
        items = problems.refused(ctx.db)
        self.refused_frame.setVisible(bool(items))
        self.refused_text.setText("The server refused these. What you saw on screen has been put back to the server's version.\n" +
                                  "\n".join(f"- {i['what']}: {i['reason']}" for i in items))
        self.rate_text.setText(rates.describe(ctx.db))
        self.rate_frame.setVisible(user.get("role") in ("owner", "manager", "accountant"))
        manager = user.get("role") in ("owner", "manager")
        self.staff_frame.setVisible(manager)
        self.lists_frame.setVisible(manager)
        recent = payments.list_exchanges(ctx.db, 5)
        self.swap_text.setText("Cash that moved outside a payment: change handed back and swaps between KES and USD.\n" +
                               ("\n".join(f"{when(x['created_at'])[:11]}  {'Swap' if x['kind'] == 'currency_swap' else 'Change'}: received {money(x['from_amount_minor'], x['from_currency'])}, "
                                          f"paid out {money(x['to_amount_minor'], x['to_currency'])}" + (f"  (rate {x['rate']})" if x["kind"] == "currency_swap" else f"  ({x['shipment_ref'] or ''})") for x in recent)
                                if recent else "None yet."))
        self.staff.clear()
        for person in ctx.accounts.users():
            if person["id"] != user.get("id") and (user.get("role") == "owner" or person["role"] != "owner"):
                self.staff.addItem(f"{person['name']} ({person['role']})", person["id"])

    def staff_dialog(self) -> None:
        StaffDialog(self.ctx, self.window.user, self).exec()
        self.window.data_changed()

    def branch_dialog(self) -> None:
        BranchDialog(self.ctx, self.window.user, self).exec()
        self.window.data_changed()

    def viewers_dialog(self) -> None:
        ViewersDialog(self.ctx, self.window.user, self).exec()

    def activity(self) -> None:
        ActivityDialog(self.ctx, self).exec()

    def computers(self) -> None:
        ComputersDialog(self.ctx, self).exec()

    def check_updates(self) -> None:
        from sync import remote
        from sync.http import Locked, Offline, Refused
        try:
            answer = remote.check_for_updates(self.ctx.api, public_key_hex=self.ctx.licence.public_key)
        except (Offline, Locked, Refused) as error:
            show_error(self, "Check for updates", f"This needs the internet: {error}")
            return
        if answer["state"] == "current" or not answer["release"]:
            show_info(self, "Check for updates", answer["message"] + ("\n\n" + answer["release"]["notes"] if answer["release"] and answer["release"].get("notes") else ""))
            return
        from PySide6.QtWidgets import QMessageBox
        notes = answer["release"].get("notes") or ""
        ask = QMessageBox.question(self, "Update available", f"{answer['message']}\n\n{notes}\n\nDownload it now? It is checked before you can run it.")
        if ask != QMessageBox.StandardButton.Yes:
            return
        self.download_update(answer["release"])

    def download_update(self, release: dict) -> None:
        from sync import updater
        try:
            path = updater.download(release, self.ctx.data_dir / "updates")
        except (ValueError, OSError) as error:
            show_error(self, "Download", str(error))
            return
        show_info(self, "Downloaded", f"The installer was downloaded and checked:\n{path}\n\nClose this program, run that file, and open the program again. Your data is kept.")
        import os
        import sys
        if sys.platform == "win32":
            os.startfile(path.parent)  # noqa: S606  (opens the folder, so the person starts the installer themselves)

    def reseed(self) -> None:
        from PySide6.QtWidgets import QMessageBox
        from sync import reseed
        from sync.http import Locked, Offline, Refused
        try:
            state = reseed.status(self.ctx.api)
        except (Offline, Locked, Refused) as error:
            show_error(self, "Re-send", f"This needs the internet: {error}")
            return
        if not state["reseed_open"]:
            show_info(self, "Re-send", "The server is not accepting re-sent data. This is only used after the server's database was restored from a backup: your supplier opens a recovery window first.")
            return
        ask = QMessageBox.question(self, "Re-send all my data", "Send every record on this computer back to the server? The server only adds what it is missing; nothing it already has is changed. It can take a few minutes.")
        if ask != QMessageBox.StandardButton.Yes:
            return
        count = reseed.queue_all(self.ctx.db, self.window.user["id"])
        show_info(self, "Re-send", f"{count} record(s) are queued and will be sent in the next few minutes.")
        self.window.sync_now()

    def restore(self) -> None:
        dialog = RestoreDialog(self.ctx, self)
        if dialog.exec() and dialog.restored:
            show_info(self, "Restored", f"The backup was put back. A safety copy of the previous data is in the backups folder ({dialog.safety.name}).\n\nThe program will now close. Open it again to continue; it will fetch anything newer from the other computers.")
            from PySide6.QtWidgets import QApplication
            QApplication.quit()

    def print_settings(self) -> None:
        PrintSettingsDialog(self.ctx, self.window.user, self).exec()

    def print_history(self) -> None:
        HistoryDialog(self.ctx, self.window.user, self).exec()

    def edit_lists(self) -> None:
        ListsDialog(self.ctx, self.window.user, self).exec()
        self.window.data_changed()

    def record_swap(self) -> None:
        if SwapDialog(self.ctx, self.window.user, self).exec():
            self.window.data_changed()

    def clear_refused(self) -> None:
        problems.clear(self.ctx.db)
        self.window.refresh_refused()
        self.refresh()

    def confirm_rate_jump(self, old: str, new: str) -> bool:
        from PySide6.QtWidgets import QMessageBox
        ask = QMessageBox.question(self, "Exchange rate", f"The rate was {old} and you typed {new}. That is a big change. Is it right?")
        return ask == QMessageBox.StandardButton.Yes

    def save_rate(self) -> bool:
        try:
            current = rates.current(self.ctx.db)
            typed = self.rate_edit.text().strip()
            if current and typed:
                from decimal import Decimal, InvalidOperation
                try:
                    old, new = Decimal(current["rate"]), Decimal(typed.replace(",", ""))
                    if old > 0 and abs(new - old) / old > Decimal("0.2") and not self.confirm_rate_jump(current["rate"], typed):
                        return False
                except InvalidOperation:
                    pass                                                       # set_rate below gives the proper message
            rates.set_rate(self.ctx.db, self.window.user["id"], self.rate_edit.text())
        except (ValueError, NotAllowed) as error:
            self.rate_message.setText(str(error))
            return False
        self.rate_message.setText("")
        self.rate_edit.clear()
        self.window.data_changed()
        return True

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
        password = self.ctx.accounts.reset_password_for(self.window.user["id"], target)
        show_info(self, "Temporary password", f"The temporary password for {self.staff.currentText()} is {password}.\n\nTell them privately. They will choose their own at the next sign-in.")
