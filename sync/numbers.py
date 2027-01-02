"""Reference numbers that work offline: each PC is given a range by the server and uses it without asking again."""


class NoNumbersLeft(ValueError):                 # a ValueError, so every screen shows its sentence instead of crashing
    pass


def format_reference(prefix: str, branch_code: str, year: int, number: int) -> str:
    return f"{prefix}-{branch_code}-{year}-{number:06d}"


def package_reference(shipment_ref: str, package_no: int) -> str:
    return f"{shipment_ref}-P{package_no:02d}"


def remaining(conn, scope: str, year: int) -> int:
    return conn.execute("SELECT COALESCE(SUM(last - next + 1), 0) FROM number_blocks WHERE scope = ? AND year = ? AND next <= last", (scope, year)).fetchone()[0]


def take(conn, scope: str, year: int) -> int:
    """The next free number. Must be called inside the same transaction that saves the thing that uses it."""
    row = conn.execute("SELECT id, next FROM number_blocks WHERE scope = ? AND year = ? AND next <= last ORDER BY id LIMIT 1", (scope, year)).fetchone()
    if not row:
        raise NoNumbersLeft("No reference numbers are left on this computer. Connect to the internet to get more.")
    conn.execute("UPDATE number_blocks SET next = next + 1 WHERE id = ?", (row["id"],))
    return row["next"]


def add_block(conn, scope: str, year: int, start: int, end: int) -> None:
    conn.execute("INSERT INTO number_blocks (scope, year, next, last) VALUES (?, ?, ?, ?)", (scope, year, start, end))
