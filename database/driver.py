"""The ONE place that knows which encrypted-SQLite library is used. If Phase 0 on Windows rejects it, only this file changes."""
from sqlcipher3 import dbapi2 as driver  # SQLCipher through the sqlcipher3-wheels package

DatabaseError = driver.DatabaseError
Row = driver.Row


def connect(path, key: bytes):
    """Open (or create) an encrypted database. Raises DatabaseError when the key is wrong or the file is damaged."""
    conn = driver.connect(str(path), timeout=30, check_same_thread=False)
    conn.row_factory = driver.Row
    conn.execute(f"PRAGMA key = \"x'{key.hex()}'\"")
    conn.execute("SELECT count(*) FROM sqlite_master").fetchone()  # fails here when the key is wrong
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = FULL")  # a sale must survive a power cut
    return conn
