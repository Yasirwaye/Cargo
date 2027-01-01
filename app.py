"""Application entry point. Run with: python app.py"""
import logging
import os
import sys
from logging.handlers import RotatingFileHandler

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

import config
from app_context import AppContext
from licensing import remember
from sync import provisioning
from sync.http import Offline, Refused
from sync.qt_worker import SyncController
from ui.dialogs.enroll_dialog import EnrollDialog
from ui.dialogs.account_dialogs import SignInDialog
from ui.main_window import MainWindow
from ui.styles.theme_engine import apply_theme, show_info

logger = logging.getLogger("labuuh")


def setup_logging() -> None:
    config.APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
                        handlers=[logging.StreamHandler(), RotatingFileHandler(config.LOG_PATH, maxBytes=1_000_000, backupCount=3, encoding="utf-8")])


def report_unexpected_error(exc_type, exc, tb) -> None:
    """Without this, Qt may close the whole app when any button handler fails."""
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc, tb)
        return
    logger.critical("Unexpected error", exc_info=(exc_type, exc, tb))
    QMessageBox.critical(None, config.APP_NAME, f"Something went wrong:\n\n{exc}\n\nDetails were saved to:\n{config.LOG_PATH}")


def sign_in(window: MainWindow, ctx) -> bool:
    dialog = SignInDialog(ctx, window)
    if dialog.exec():
        window.signed_out = False
        window.set_user(dialog.user)
        return True
    return False


def selftest() -> int:
    """Used by the build: start the packaged program with no screen and no server, prove every part loads, print one line of JSON, exit."""
    import json
    import tempfile
    from pathlib import Path

    from app_context import AppContext
    from database import driver, keystore
    from sync.engine import RULES

    app = QApplication(sys.argv)
    apply_theme(app)
    ctx = AppContext(Path(tempfile.mkdtemp()), machine_id="LBC-PC-0000-0001")
    ctx.db.set_setting("tenant_name", "Selftest")
    window = MainWindow(ctx)                                     # the real screens, so a missing Qt plugin, icon or style would show up here
    SignInDialog(ctx, window)
    assert not window.grab().isNull()
    from printing import render, samples, sheet            # fonts bundled, and a label really draws
    assert sheet.load_fonts(), "the bundled fonts did not load"
    label = render.to_images(samples.label(1))[0]
    assert not label.isNull() and label.width() > 700
    from database.init_db import latest_version
    with ctx.db.get_db() as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == latest_version() >= 4
    assert ctx.db.integrity_ok() and not ctx.db.path.read_bytes().startswith(b"SQLite format 3")
    print(json.dumps({"selftest": "ok", "version": config.APP_VERSION, "frozen": bool(getattr(sys, "frozen", False)), "driver": driver.driver.__name__,
                      "key_protection": keystore.BACKEND, "rules": len(RULES["transitions"]), "database_encrypted": True, "fonts": True, "schema_version": latest_version()}))
    return 0


def data_check(make: bool) -> int:
    """Used by the build to prove that installing a NEWER version over an older one keeps the data: --make-test-data writes a record into the data folder (LBC_DATA_DIR),
    --check-test-data reads it back after the upgrade. Prints one line of JSON."""
    import json
    import uuid

    from database.init_db import latest_version

    ctx = AppContext(config.APP_DATA_DIR, machine_id="LBC-PC-0000-0002")
    if make:
        with ctx.db.get_db(write=True) as conn:
            conn.execute("INSERT OR REPLACE INTO customers (id, tenant_id, branch_id, name, phone, phone_normalized, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
                         ("00000000-0000-4000-8000-00000000c0de", "T", "B", "Kept across the upgrade", "0700000000", "254700000000", "2027-01-01T00:00:00Z", "2027-01-01T00:00:00Z"))
            conn.execute("INSERT OR REPLACE INTO app_config (key, value) VALUES ('upgrade_marker', ?)", (str(uuid.uuid4()),))
        print(json.dumps({"test_data": "made"}))
        return 0
    with ctx.db.get_db() as conn:
        kept = conn.execute("SELECT name FROM customers WHERE id = '00000000-0000-4000-8000-00000000c0de'").fetchone()
        version = conn.execute("PRAGMA user_version").fetchone()[0]
    ok = bool(kept) and kept["name"] == "Kept across the upgrade" and ctx.db.integrity_ok() and version == latest_version()
    print(json.dumps({"test_data": "kept" if ok else "LOST", "schema_version": version}))
    return 0 if ok else 1


def main() -> int:
    if "--selftest" in sys.argv:
        return selftest()
    if "--make-test-data" in sys.argv or "--check-test-data" in sys.argv:
        return data_check("--make-test-data" in sys.argv)
    app = QApplication(sys.argv)
    app.setApplicationName(config.APP_NAME)
    setup_logging()
    apply_theme(app)
    try:
        ctx = AppContext(config.APP_DATA_DIR, machine_id=os.environ.get("LBC_MACHINE_ID") or None)
        apply_theme(app, ctx.db.get_setting("theme") or "light")                                  # the white look is the default; the header button switches and remembers       # LBC_MACHINE_ID: lets one laptop run several test "computers" (tools/demo.py)
        problems = ctx.startup_checks()
        if not ctx.enrolled and os.environ.get("LBC_ENROL_CODE"):                                      # test aid only: skips typing the one-time code
            ctx.enroll(config.SERVER_URL, os.environ["LBC_ENROL_CODE"])
    except Exception as exc:  # noqa: BLE001
        logger.critical("Startup failed", exc_info=True)
        QMessageBox.critical(None, f"{config.APP_NAME} could not start", f"{exc}\n\nDetails were saved to:\n{config.LOG_PATH}")
        return 1
    if not ctx.enrolled:
        path, data = provisioning.find(ctx.data_dir)                           # zero typing: an enrol.json placed by whoever installed the program
        if data:
            try:
                ctx.db.set_setting("device_label", data["label"])
                ctx.enroll(data["server"], data["code"])
                provisioning.used(path)
            except (Refused, Offline, ValueError) as error:
                logger.warning("Automatic enrolment failed: %s", error)
        if not ctx.enrolled and not EnrollDialog(ctx, prefill=data).exec():        # it fell through: show the box with what the file said already typed in
            return 0
    window = MainWindow(ctx)
    controller = SyncController(ctx, app)
    controller.cycle_done.connect(window.apply_cycle)
    window.sync_requested.connect(controller.trigger)
    window.show()
    sys.excepthook = report_unexpected_error
    app.aboutToQuit.connect(controller.stop)
    if problems:
        show_info(window, config.APP_NAME, "\n".join(problems))
    hourly = QTimer(app)
    hourly.timeout.connect(lambda: ctx.backup("hourly"))
    hourly.start(60 * 60 * 1000)
    controller.start()
    if not ctx.accounts.users():                       # a new computer has no staff list until its first sync
        from sync.cycle import run_cycle
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            run_cycle(ctx)
        finally:
            QApplication.restoreOverrideCursor()
    person = remember.remembered(ctx.db, ctx.accounts, ctx.clock)               # "keep me signed in" from a recent session
    if person:
        window.signed_out = False
        window.set_user(person)
    elif not sign_in(window, ctx):
        return 0
    window.sign_out_button.clicked.connect(lambda: QTimer.singleShot(0, lambda: sign_in(window, ctx) or app.quit()))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
