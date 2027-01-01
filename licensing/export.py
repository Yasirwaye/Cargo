"""Export everything to CSV files. This must work in EVERY lock state: the company's data is always theirs."""
import csv
from pathlib import Path

from sync.engine import RULES


def export_all(db, folder) -> dict:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    counts = {}
    with db.get_db() as conn:
        for table in RULES["synced_tables"]:
            columns = [r["name"] for r in conn.execute(f"PRAGMA table_info({table})")]
            rows = conn.execute(f"SELECT {', '.join(columns)} FROM {table} ORDER BY id").fetchall()
            if table == "users":
                columns = [c for c in columns if c != "pin_hash"]   # never write PIN verifiers into a spreadsheet
                rows = [[r[c] for c in columns] for r in rows]
            with open(folder / f"{table}.csv", "w", newline="", encoding="utf-8-sig") as file:   # utf-8-sig so Excel reads it correctly
                writer = csv.writer(file)
                writer.writerow(columns)
                writer.writerows(rows)
            counts[table] = len(rows)
    import config
    from datetime import datetime
    (folder / "export_info.txt").write_text(
        f"Labuuh Cargo data export\nCompany: {db.get_setting('tenant_name')}\nBranch: {db.get_setting('branch_name')}\nProgram version: {config.APP_VERSION}\n"
        f"Exported: {datetime.now():%Y-%m-%d %H:%M:%S}\n\nOne CSV file per table; amounts are in minor units (cents). PIN verifiers are never exported.\n\n"
        + "\n".join(f"{table}: {n} rows" for table, n in counts.items()) + "\n", encoding="utf-8")
    return counts
