"""Export everything to CSV files. This must work in EVERY lock state: the company's data is always theirs."""
import csv
from pathlib import Path

from phase0.sync.client import TABLE_COLUMNS


def export_all(conn, folder: Path) -> dict:
    folder.mkdir(parents=True, exist_ok=True)
    counts = {}
    for table, columns in TABLE_COLUMNS.items():
        rows = conn.execute(f"SELECT {', '.join(columns)} FROM {table} ORDER BY id").fetchall()
        with open(folder / f"{table}.csv", "w", newline="", encoding="utf-8") as file:
            writer = csv.writer(file)
            writer.writerow(columns)
            writer.writerows(rows)
        counts[table] = len(rows)
    return counts
