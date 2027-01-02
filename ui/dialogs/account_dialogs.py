"""Signing in with an email address and a password, making an account, and choosing a new password."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QLineEdit, QPushButton, QStackedLayout, QVBoxLayout, QWidget

from licensing import remember
from licensing.accounts import ROLES, validate_password
from ui import icons
from ui.styles.theme_engine import Palette
from ui.widgets import button, label, row

ROLE_NAMES = {"owner": "Owner", "manager": "Manager", "counter": "Counter", "warehouse": "Warehouse", "accountant": "Accountant"}


def password_box(placeholder: str) -> QLineEdit:
    """A password field with an eye button: press it to see what you typed, press again to hide it."""
    box = QLineEdit()
    box.setEchoMode(QLineEdit.EchoMode.Password)
    box.setPlaceholderText(placeholder)
    box.setMaxLength(72)
    action = box.addAction(icons.icon("eye", Palette.TEXT_MUTED, 18), QLineEdit.ActionPosition.TrailingPosition)
    action.setToolTip("Show or hide the password")

    def toggle() -> None:
        hidden = box.echoMode() == QLineEdit.EchoMode.Password
        box.setEchoMode(QLineEdit.EchoMode.Normal if hidden else QLineEdit.EchoMode.Password)
        action.setIcon(icons.icon("eye_off" if hidden else "eye", Palette.TEXT_MUTED, 18))
    action.triggered.connect(toggle)
    box.toggle_visible = toggle
    return box


def link(text: str, handler) -> QPushButton:
    widget = button(text, handler, "rowLink")
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    return widget


class SignInDialog(QDialog):
    """The first thing a person sees: email and password, and a link to make an account."""

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx, self.user = ctx, None
        self.setWindowTitle("Sign in")
        self.setMinimumWidth(400)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedLayout()
        outer.addLayout(self.stack)
        self.stack.addWidget(self._sign_in_page())
        self.stack.addWidget(self._register_page())

    # ---- sign in ---------------------------------------------------------------------------------------------------
    def _sign_in_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(26, 24, 26, 22)
        layout.setSpacing(10)
        layout.addWidget(label(self.ctx.tenant_name or "Labuuh Cargo", "shop"))
        layout.addWidget(label(f"{self.ctx.branch_name}: sign in to continue", "caption"))
        layout.addSpacing(6)
        self.email = QLineEdit()
        self.email.setPlaceholderText("Email address")
        self.password = password_box("Password")
        self.password.returnPressed.connect(self.attempt)
        self.email.returnPressed.connect(self.password.setFocus)
        self.keep = QCheckBox("Keep me signed in on this computer (12 hours)")
        self.keep.setToolTip("Next time the program opens you go straight in. Signing out turns this off. Do not use it on a shared computer.")
        self.message = label("", "hint")
        self.message.setWordWrap(True)
        for widget in (self.email, self.password, self.keep, self.message):
            layout.addWidget(widget)
        layout.addLayout(row(button("Sign in", self.attempt, "primary")))
        layout.addLayout(row(link("Create an account", lambda: self.stack.setCurrentIndex(1)), button("Reload staff list", self.reload, "quiet"), 1))
        return page

    def reload(self) -> None:
        from sync.cycle import run_cycle
        result = run_cycle(self.ctx)
        self.message.setText("Updated." if not result.error else f"Could not update: {result.error}")

    def attempt(self) -> bool:
        result, person = self.ctx.accounts.sign_in_email(self.email.text(), self.password.text())
        if result == "must_change":
            dialog = ChoosePasswordDialog(self.ctx.accounts, person["id"], person["id"], person["name"], self)
            if not dialog.exec():
                self.message.setText("You need to choose a password to continue.")
                return False
            result = "ok"
        if result == "ok":
            self.user = next(u for u in self.ctx.accounts.users() if u["id"] == person["id"])
            remember.remember(self.ctx.db, person["id"], self.ctx.clock) if self.keep.isChecked() else remember.forget(self.ctx.db)
            self.accept()
            return True
        self.password.clear()
        self.message.setText({"wrong": "The email or the password is not right.",
                              "pending": "Your account is waiting for an owner or manager to approve it. Try again later.",
                              "disabled": "This account is switched off. Ask the owner.",
                              "locked": f"Too many wrong tries. Wait {self.ctx.accounts.lockout_remaining(person['id']) if person else 30} seconds.",
                              "unknown": "The email or the password is not right.",
                              "offline_expired": "This computer has not been connected to the internet for more than 7 days. Connect it and press Reload staff list, then sign in."}[result])
        return False

    # ---- make an account ---------------------------------------------------------------------------------------------
    def _register_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(26, 24, 26, 22)
        layout.setSpacing(10)
        layout.addWidget(label("Create an account", "shop"))
        intro = label("The first account of a company is its owner. Everyone else is switched on by an owner or manager.", "caption")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.r_email = QLineEdit()
        self.r_email.setPlaceholderText("Email address")
        self.r_role = QComboBox()
        for key in ROLES:
            self.r_role.addItem(ROLE_NAMES[key], key)
        self.r_role.setCurrentIndex(self.r_role.findData("counter"))
        self.r_pass = password_box("Password (8 or more, letters and numbers)")
        self.r_confirm = password_box("Confirm password")
        self.r_message = label("", "hint")
        self.r_message.setWordWrap(True)
        for widget in (self.r_email, self.r_role, self.r_pass, self.r_confirm, self.r_message):
            layout.addWidget(widget)
        layout.addLayout(row(button("Create account", self.register, "primary")))
        layout.addLayout(row(link("Back to sign in", lambda: self.stack.setCurrentIndex(0)), 1))
        return page

    def register(self) -> bool:
        try:
            made = self.ctx.accounts.register(self.r_email.text(), self.r_role.currentData(), self.r_pass.text(), self.r_confirm.text())
        except ValueError as error:
            self.r_message.setText(str(error))
            return False
        self.email.setText(self.r_email.text().strip())
        for box in (self.r_email, self.r_pass, self.r_confirm):
            box.clear()
        self.r_message.setText("")
        self.stack.setCurrentIndex(0)
        self.password.clear()
        self.message.setText("Account created. You can sign in now." if made["status"] == "active" else "Account created. It must be approved by an owner or manager before you can sign in.")
        return True


class ChoosePasswordDialog(QDialog):
    """A new password: at first sign-in with a temporary one, or after a reset. Saved on this PC and sent to the others."""

    def __init__(self, accounts, actor_id: str, target_id: str, name: str, parent=None):
        super().__init__(parent)
        self.accounts, self.actor_id, self.target_id = accounts, actor_id, target_id
        self.setWindowTitle("Choose a password")
        self.setMinimumWidth(380)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(10)
        layout.addWidget(label(f"{name}, choose your password", "heading"))
        layout.addWidget(label("At least 8 characters, with letters and numbers.", "caption"))
        self.first, self.second = password_box("New password"), password_box("Type it again")
        self.message = label("", "hint")
        layout.addWidget(self.first)
        layout.addWidget(self.second)
        layout.addWidget(self.message)
        layout.addLayout(row(button("Save password", self.save, "primary")))

    def save(self) -> bool:
        try:
            if self.first.text() != self.second.text():
                raise ValueError("The two passwords are not the same.")
            validate_password(self.first.text())
            self.accounts.set_password(self.actor_id, self.target_id, self.first.text())
        except ValueError as error:
            self.message.setText(str(error))
            return False
        self.accept()
        return True
