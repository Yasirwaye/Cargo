"""Everything one running copy of the app needs, wired together: this PC's database, identity, server connection, licence and staff accounts."""
import logging
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import config
from database import keystore
from database.connection import Database
from database.init_db import init_database
from licensing.accounts import Accounts
from licensing.hardware import get_machine_id
from licensing.service import LicenceService
from sync import http
from sync.engine import SyncEngine
from sync.enrolment import save_enrolment
from sync.identity import Identity

logger = logging.getLogger("labuuh.app")


class AppContext:
    def __init__(self, data_dir: Path, machine_id: str = None, *, clock=time.time, today=date.today):
        self.data_dir, self.clock, self.today = Path(data_dir), clock, today
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db = Database(self.data_dir / "cargo.db", self._load_or_create_key())
        self.backup_dir = self.data_dir / "backups"
        init_database(self.db, self.backup_dir)
        self.machine_id = machine_id or get_machine_id()
        self.identity = Identity.load_or_create(self.data_dir, self.machine_id)
        self.accounts = Accounts(self.db, clock=clock)
        self.api = self.engine = self.licence = None
        if self.enrolled:
            self._connect()

    def _load_or_create_key(self) -> bytes:
        path = self.data_dir / "db.key"
        if path.exists():
            return keystore.unprotect(path.read_bytes())
        key = keystore.new_key()
        path.write_bytes(keystore.protect(key))   # the database key is only ever stored wrapped by Windows
        return key

    # ---- enrolment ----------------------------------------------------------------------------------------------
    @property
    def enrolled(self) -> bool:
        return bool(self.db.get_setting("tenant_id"))

    def enroll(self, server_url: str, code: str) -> None:
        """Register this PC with a one-time code from the owner. Raises sync.http.Refused / Offline with a message for the screen."""
        answer = http.enroll(server_url, self.identity, code, label=self.db.get_setting("device_label"))
        save_enrolment(self.db, answer)
        self.db.set_setting("server_url", server_url.rstrip("/"))
        self._connect()
        self.licence.refresh()

    def _connect(self) -> None:
        self.api = http.Api(self.db.get_setting("server_url") or config.SERVER_URL, self.identity, clock=self.clock)
        self.engine = SyncEngine(self.db, self.api)
        self.licence = LicenceService(self.db, self.api, self.machine_id, clock=self.clock, today=self.today)

    # ---- small facts the screens need ---------------------------------------------------------------------------
    def year(self) -> int:
        return (datetime.now(timezone.utc) + timedelta(hours=3)).year    # both branches are in East Africa Time (UTC+3)

    @property
    def branch_name(self) -> str:
        return self.db.get_setting("branch_name") or self.db.get_setting("branch_code")

    @property
    def tenant_name(self) -> str:
        return self.db.get_setting("tenant_name")

    # ---- backups ------------------------------------------------------------------------------------------------
    def backup(self, kind: str) -> Path:
        keep = config.HOURLY_BACKUPS_KEPT if kind == "hourly" else config.DAILY_BACKUPS_KEPT
        return self.db.rolling_backup(self.backup_dir, kind, keep)

    def daily_backup_done_today(self) -> bool:
        return any(self.backup_dir.glob(f"daily-{self.today():%Y%m%d}-*.db"))

    def startup_checks(self) -> list:
        """Run when the app opens. Returns problems to tell the user about (an empty list is good)."""
        problems = []
        if not self.db.integrity_ok():
            backups = sorted(self.backup_dir.glob("hourly-*.db")) + sorted(self.backup_dir.glob("daily-*.db"))
            problems.append("The database file is damaged." + (" The newest backup can be restored from Management." if backups else ""))
        elif not self.daily_backup_done_today():
            try:
                self.backup("daily")
            except Exception:  # noqa: BLE001  a failed backup must not stop the shop from opening
                logger.exception("Daily backup failed")
                problems.append("Today's automatic backup could not be made.")
        return problems
