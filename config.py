"""Single source of truth for names, paths and limits."""
import os
from pathlib import Path

APP_NAME = "Labuuh Cargo"
APP_VERSION = "0.1.0"
USER_AGENT = f"LabuuhCargo/{APP_VERSION}"  # Cloudflare refuses Python's own client name (error 1010)

CURRENCIES = {"KES": "Kenyan shilling", "USD": "US dollar"}
DEFAULT_CURRENCY = "KES"

APP_DATA_DIR = Path(os.environ.get("LBC_DATA_DIR", Path.home() / ".labuuh_cargo"))
DB_PATH = APP_DATA_DIR / "cargo.db"
BACKUP_DIR = APP_DATA_DIR / "backups"
LOG_PATH = APP_DATA_DIR / "app.log"
DAILY_BACKUPS_KEPT = 14
HOURLY_BACKUPS_KEPT = 24

SERVER_URL = os.environ.get("LBC_SERVER", "https://labuuh-cargo-test.yasirwaye.workers.dev")  # the TEST server; the production build sets LBC_SERVER to its own address
SYNC_EVERY_SECONDS = 60
