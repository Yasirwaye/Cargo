"""Opens the encrypted local database (SQLCipher through sqlcipher3-wheels)."""
from sqlcipher3 import dbapi2 as sqlcipher


def connect(path, key: bytes, *, wal: bool = True):
    """Open (or create) an encrypted database. Raises sqlcipher.DatabaseError when the key is wrong."""
    conn = sqlcipher.connect(str(path), timeout=30, check_same_thread=False)
    conn.execute(f"PRAGMA key = \"x'{key.hex()}'\"")
    conn.execute("SELECT count(*) FROM sqlite_master").fetchone()  # fails here when the key is wrong
    conn.execute("PRAGMA foreign_keys = ON")
    if wal:
        conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = FULL")  # a sale must survive a power cut
    return conn
