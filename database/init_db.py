"""Creates the database, and upgrades it from an older version with a verified backup first."""
import logging
from pathlib import Path

from database.connection import Database, split_statements

logger = logging.getLogger("labuuh.init_db")

SQL_DIR = Path(__file__).parent
SCHEMA_VERSION = 1
UPGRADE_DIR = SQL_DIR / "upgrades"     # 0002_something.sql takes version 1 to 2; shared with the cloud database


def latest_version() -> int:
    return max([SCHEMA_VERSION, *upgrade_files()])


def schema_sql() -> str:
    return (SQL_DIR / "business_tables.sql").read_text(encoding="utf-8") + "\n" + (SQL_DIR / "local_infra.sql").read_text(encoding="utf-8")


def upgrade_files() -> dict:
    """{target version: sql text} for every upgrade file found."""
    found = {}
    if UPGRADE_DIR.exists():
        for file in sorted(UPGRADE_DIR.glob("[0-9][0-9][0-9][0-9]_*.sql")):
            found[int(file.name[:4])] = file.read_text(encoding="utf-8")
    return found


def current_version(conn) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def init_database(db: Database, backup_dir, *, upgrades: dict = None, target: int = None) -> str:
    """Returns 'created', 'upgraded' or 'current'. `upgrades` and `target` are for tests; the app uses the defaults."""
    upgrades = upgrades if upgrades is not None else upgrade_files()
    target = target if target is not None else max([SCHEMA_VERSION, *upgrades])
    conn = db.connect()
    try:
        version = current_version(conn)
        empty = conn.execute("SELECT count(*) FROM sqlite_master WHERE type = 'table'").fetchone()[0] == 0
    finally:
        conn.close()
    if empty:
        conn = db.connect()
        try:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE")
            for statement in split_statements(schema_sql()):
                conn.execute(statement)
            for number in range(SCHEMA_VERSION + 1, target + 1):
                for statement in split_statements(upgrades[number]):
                    conn.execute(statement)
            conn.execute(f"PRAGMA user_version = {target}")
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()
        return "created"
    if version == target:
        return "current"
    if version > target:
        raise RuntimeError("This database was made by a newer version of Labuuh Cargo. Install the newest version.")
    missing = [n for n in range(version + 1, target + 1) if n not in upgrades]
    if missing:
        raise RuntimeError(f"No upgrade to database version {missing[0]}.")
    db.rolling_backup(backup_dir, f"before-upgrade-to-{target}", keep=5)   # raises, and nothing is changed, if the copy does not verify
    conn = db.connect()
    try:
        conn.isolation_level = None
        conn.execute("BEGIN IMMEDIATE")
        for number in range(version + 1, target + 1):
            for statement in split_statements(upgrades[number]):
                conn.execute(statement)
        conn.execute(f"PRAGMA user_version = {target}")
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")  # all or nothing: the database stays at its old version
        raise
    finally:
        conn.close()
    logger.info("Database upgraded from %s to %s", version, target)
    return "upgraded"
