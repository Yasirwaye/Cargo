"""Management dialogs: staff and roles, company details, the computers of the branch, the activity log, restoring a backup."""
from PySide6.QtWidgets import QComboBox, QLineEdit, QPlainTextEdit

import config
from database import backups
from database.queries import branding, money, staff
from database.queries.permissions import NotAllowed
from sync import remote
from sync.http import Locked, Offline, Refused
from ui.dialogs.shipment_dialogs import _Dialog
from ui.styles.theme_engine import show_info
from ui.tabs.common import fill_table, make_table, selected_id, when
from ui.widgets import button, label, row

ROLE_NAMES = {"owner": "Owner", "manager": "Manager", "counter": "Counter", "warehouse": "Warehouse", "accountant": "Accountant"}


class StaffDialog(_Dialog):
    def __init__(self, ctx, user, parent=None):
        super().__init__("Staff and roles", parent, width=600)
        self.ctx, self.user = ctx, user
        self.table = make_table(["Name", "Role", "Status", "PIN"], [220, 110, 90, 120])
        self.table.setMinimumHeight(220)
        self.role = QComboBox()
        for key, name in ROLE_NAMES.items():
            if key != "owner" or user["role"] == "owner":
                self.role.addItem(name, key)
        self.name = QLineEdit()
        self.name.setPlaceholderText("Name of the new person")
        self.email = QLineEdit()
        self.email.setPlaceholderText("Their email address (they sign in with it)")
        self.layout_.addWidget(self.table)
        self.layout_.addLayout(row(button("Change role to the one chosen below", self.change_role, "quiet"), button("Switch off / on", self.toggle, "quiet"),
                                   button("Give temporary password", self.temp_pin, "quiet"), 1))
        self.layout_.addWidget(self.name)
        self.layout_.addWidget(self.email)
        self.layout_.addLayout(row(self.role, button("Add this person", self.add, "secondary")))
        self.layout_.addWidget(label("People are switched off, never deleted, so the records they made stay. A new person gets a temporary password to choose their own at first sign-in.", "caption"))
        self.layout_.addWidget(self.message)
        self.layout_.addLayout(row(button("Done", self.accept, "primary")))
        self.show_staff()

    def show_staff(self) -> None:
        self.people = staff.list_staff(self.ctx.db)
        fill_table(self.table, [[p["name"], ROLE_NAMES.get(p["role"], p["role"]), "Working" if p["status"] == "active" else "Switched off",
                                 "not set" if p["no_pin"] else "set"] for p in self.people], ids=[p["id"] for p in self.people])

    def _do(self, action, *args) -> bool:
        try:
            action(self.ctx.db, self.user["id"], *args)
        except (ValueError, NotAllowed) as error:
            self.message.setText(str(error))
            return False
        self.message.setText("")
        self.show_staff()
        return True

    def _selected(self):
        person = next((p for p in self.people if p["id"] == selected_id(self.table)), None)
        if not person:
            self.message.setText("Select a person in the table first.")
        return person

    def add(self) -> None:
        name = self.name.text()
        if not self.email.text().strip():
            self.message.setText("Type their email address: they sign in with it.")
            return
        try:
            uid = staff.add_staff(self.ctx.db, self.user["id"], name, self.role.currentData(), self.email.text())
            password = self.ctx.accounts.reset_password_for(self.user["id"], uid)
        except (ValueError, NotAllowed) as error:
            self.message.setText(str(error))
            return
        self.name.clear()
        self.email.clear()
        self.message.setText("")
        self.show_staff()
        show_info(self, "Person added", f"Temporary password for {' '.join(name.split())}: {password}\n\nTell them privately. They choose their own password the first time they sign in.")

    def change_role(self) -> None:
        person = self._selected()
        if person:
            self._do(staff.set_role, person["id"], self.role.currentData())

    def toggle(self) -> None:
        person = self._selected()
        if person:
            self._do(staff.set_active, person["id"], person["status"] != "active")

    def temp_pin(self) -> None:
        person = self._selected()
        if not person:
            return
        try:
            password = self.ctx.accounts.reset_password_for(self.user["id"], person["id"])
        except (ValueError, NotAllowed) as error:
            self.message.setText(str(error))
            return
        show_info(self, "Temporary password", f"The temporary password for {person['name']} is {password}.\n\nTell them privately.")


class ViewersDialog(_Dialog):
    """People who may LOOK at the branch from a phone (shipments, totals, balances), never change anything. Made by an owner or manager."""

    def __init__(self, ctx, user, parent=None):
        super().__init__("Phone viewers", parent, width=560)
        self.ctx, self.user = ctx, user
        self.table = make_table(["Login name", "Name", "Status"], [150, 220, 100])
        self.table.setMinimumHeight(160)
        self.name, self.pin = QLineEdit(), QLineEdit()
        self.name.setPlaceholderText("Name of the person")
        self.pin.setPlaceholderText("A 6-digit PIN for them (not 123456 or 111111)")
        self.pin.setMaxLength(6)
        self.layout_.addWidget(label(f"They open  {ctx.db.get_setting('server_url')}/view  on their phone and sign in with the login name and PIN shown here. The page is read only and signs out by itself.", "caption"))
        self.layout_.addWidget(self.table)
        self.layout_.addLayout(row(button("Switch off / on", self.toggle, "quiet"), 1))
        self.layout_.addWidget(self.name)
        self.layout_.addWidget(self.pin)
        self.layout_.addLayout(row(button("Add this viewer", self.add, "secondary"), 1))
        self.layout_.addWidget(self.message)
        self.layout_.addLayout(row(button("Done", self.accept, "primary")))
        self.load()

    def _guard(self, action):
        try:
            return action()
        except (Offline, Locked) as error:
            self.message.setText(f"This needs the internet: {error}")
        except Refused as error:
            self.message.setText(error.body.get("message") or str(error))
        return None

    def load(self) -> None:
        self.items = self._guard(lambda: remote.viewers(self.ctx.api, self.user["id"])) or []
        fill_table(self.table, [[v["id"], v["name"], "Working" if v["status"] == "ACTIVE" else "Switched off"] for v in self.items], ids=[v["id"] for v in self.items])

    def add(self) -> None:
        made = self._guard(lambda: remote.create_viewer(self.ctx.api, self.user["id"], self.name.text(), self.pin.text()))
        if not made:
            return
        self.message.setText("")
        self.name.clear()
        self.pin.clear()
        self.load()
        show_info(self, "Viewer added", f"Login name: {made['id']}\nPIN: the one you typed\nAddress: {self.ctx.db.get_setting('server_url')}/view\n\nTell them privately.")

    def toggle(self) -> None:
        chosen = next((v for v in self.items if v["id"] == selected_id(self.table)), None)
        if not chosen:
            self.message.setText("Select a viewer in the table first.")
            return
        if self._guard(lambda: remote.set_viewer_status(self.ctx.api, self.user["id"], chosen["id"], chosen["status"] != "ACTIVE") or True):
            self.load()


class BranchDialog(_Dialog):
    """The name, address and phone printed at the top of receipts, invoices and notes, and a line at the bottom."""

    def __init__(self, ctx, user, parent=None):
        super().__init__("Company and branch details", parent, width=520)
        self.ctx, self.user = ctx, user
        current = branding.get(ctx.db)
        self.fields = {}
        for key, hint in (("display_name", "Company name as printed (leave empty to use the registered name)"), ("address", "Address"), ("phone", "Phone"), ("email", "Email")):
            edit = QLineEdit(current[key])
            edit.setPlaceholderText(hint)
            self.fields[key] = edit
            self.layout_.addWidget(label(hint.split(" (")[0], "caption"))
            self.layout_.addWidget(edit)
        self.footer = QPlainTextEdit(current["footer_text"])
        self.footer.setPlaceholderText("A line printed at the bottom of every A4 page, for example: Thank you for shipping with us")
        self.footer.setMaximumHeight(60)
        self.layout_.addWidget(label("Line at the bottom of A4 pages", "caption"))
        self.layout_.addWidget(self.footer)
        self.finish("Save")

    def run(self) -> None:
        branding.update(self.ctx.db, self.user["id"], **{k: e.text() for k, e in self.fields.items()}, footer_text=self.footer.toPlainText())


class ComputersDialog(_Dialog):
    def __init__(self, ctx, parent=None):
        super().__init__("Computers at this branch", parent, width=720)
        self.ctx = ctx
        self.table = make_table(["Name", "Version", "Status", "Last synced", "Added"], [230, 70, 90, 150, 130])
        self.table.setMinimumHeight(200)
        self.layout_.addWidget(self.table)
        self.layout_.addWidget(self.message)
        self.layout_.addLayout(row(button("Refresh", self.load, "secondary"), button("Close", self.accept, "quiet"), 1))
        self.load()

    def load(self) -> None:
        try:
            found = remote.devices(self.ctx.api)
        except (Offline, Locked, Refused) as error:
            self.message.setText(f"This needs the internet: {error}")
            return
        self.message.setText("")
        fill_table(self.table, [[(d["label"] or d["device_id"]) + ("   (this computer)" if d["this_computer"] else ""), d["app_version"], "Working" if d["status"] == "ACTIVE" else "Switched off",
                                 when(d["last_sync_at"] or "") or "never", when(d["created_at"])[:11]] for d in found])


ACTION_NAMES = {"shipment.create": "Registered a shipment", "shipment.update": "Changed shipment details", "shipment.lock": "Locked or unlocked a shipment", "package.upsert": "Added or changed a package",
                "charge.add": "Added a charge", "payment.add": "Payment", "event.add": "Recorded a step", "customer.upsert": "Customer saved", "rate.set": "Set the exchange rate",
                "cash.exchange": "Cash exchange", "reference.upsert": "Changed a list", "manifest.create": "Started a manifest", "manifest.add": "Added to a manifest", "manifest.remove": "Took off a manifest",
                "manifest.seal": "Sealed a manifest", "manifest.dispatch": "Handed over a manifest", "manifest.cancel": "Cancelled a manifest", "manifest.reopen": "Re-opened a manifest",
                "delivery.confirm": "Confirmed a delivery", "day.close": "Counted the day's cash", "day.approve": "Decided a cash count", "user.upsert": "Staff account changed",
                "user.set_pin": "PIN changed", "review.resolve": "Decided a review item", "print.record": "Printed", "branch.update": "Changed company details"}
FILTERS = [("Everything", ""), ("Money (payments, rates, exchanges)", "payment."), ("Shipments", "shipment."), ("Staff and PINs", "user."), ("Cash counts", "day."), ("Printing", "print."), ("Manifests", "manifest.")]


def describe(entry: dict) -> str:
    d = entry["detail"]
    parts = []
    if d.get("entry_type") == "reversal":
        parts.append("REVERSAL")
    if "amount_minor" in d and "currency" in d:
        parts.append(money.format_money(int(d["amount_minor"]), d["currency"]))
    for key in ("method", "type", "status", "role", "name", "decision", "reason", "doc_type", "carrier", "tracking_no", "receiver_name", "manifest_no", "business_date", "usd_in_kes"):
        if key in d:
            parts.append(f"{key.replace('_', ' ')}: {d[key]}")
    if d.get("result") and d["result"] != "applied":
        parts.append(f"({d['result']})")
    return "  ".join(parts)


class ActivityDialog(_Dialog):
    """Who did what, and on which computer. Read from the server, so it needs the internet."""

    def __init__(self, ctx, parent=None):
        super().__init__("Activity log", parent, width=920)
        self.ctx = ctx
        self.filter = QComboBox()
        for name, prefix in FILTERS:
            self.filter.addItem(name, prefix)
        self.filter.currentIndexChanged.connect(self.load)
        self.table = make_table(["When", "Who", "What", "Details", "Computer"], [165, 200, 190, 270, 150])
        self.table.setMinimumHeight(320)
        self.layout_.addWidget(self.filter)
        self.layout_.addWidget(self.table)
        self.layout_.addWidget(self.message)
        self.layout_.addLayout(row(button("Refresh", self.load, "secondary"), button("Close", self.accept, "quiet"), 1))
        self.load()

    def load(self) -> None:
        try:
            entries = remote.activity(self.ctx.api, self.filter.currentData(), 300)
        except (Offline, Locked, Refused) as error:
            self.message.setText(f"This needs the internet: {error}")
            return
        self.message.setText(f"{len(entries)} most recent entries." if entries else "Nothing recorded yet.")
        fill_table(self.table, [[when(e["at"]), f"{e['who'] or '?'}" + (f" ({e['role']})" if e["role"] else ""), ACTION_NAMES.get(e["action"], e["action"]), describe(e), e["computer"] or e["device_id"] or ""] for e in entries])


class RestoreDialog(_Dialog):
    """Put an earlier backup back. Changes that other computers already received are fetched again at the next sync; changes not yet sent from this computer are lost, so save them first."""

    def __init__(self, ctx, parent=None):
        super().__init__("Restore a backup", parent, width=640)
        self.ctx, self.restored = ctx, False
        self.table = make_table(["Backup", "Kind", "Made", "Size MB"], [240, 170, 150, 70])
        self.table.setMinimumHeight(220)
        self.found = backups.list_backups(ctx.backup_dir)
        fill_table(self.table, [[b["name"], b["label"], b["when"].strftime("%d %b %Y %H:%M"), b["size_mb"]] for b in self.found], ids=[b["name"] for b in self.found])
        self.layout_.addWidget(label("Only use this if the data is damaged or wrong. Before anything is replaced, a safety copy of what is there now is saved, so this can be undone. "
                                     "Changes typed on this computer since the backup, and not yet sent to the others, are lost: use 'Save unsent changes' first.", "caption"))
        self.layout_.addWidget(self.table)
        self.confirm = QLineEdit()
        self.confirm.setPlaceholderText("Type RESTORE to confirm")
        self.layout_.addWidget(self.confirm)
        self.finish("Restore the selected backup", "secondary")

    def run(self) -> None:
        name = selected_id(self.table)
        chosen = next((b for b in self.found if b["name"] == name), None)
        if not chosen:
            raise ValueError("Select a backup in the table first.")
        if self.confirm.text().strip() != "RESTORE":
            raise ValueError("Type RESTORE in the box to confirm.")
        self.safety = self.ctx.db.restore_from(chosen["path"], self.ctx.backup_dir)
        self.restored = True
