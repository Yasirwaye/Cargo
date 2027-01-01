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
    import re
    with db.get_db() as conn:                                        # the attached photos and documents, one folder per shipment, as far as they are on this computer
        files = conn.execute("SELECT a.id, a.filename, a.kind, s.ref, f.data FROM attachments a JOIN shipments s ON s.id = a.shipment_id JOIN attachment_files f ON f.id = a.id").fetchall()
        missing = conn.execute("SELECT count(*) FROM attachments a WHERE NOT EXISTS (SELECT 1 FROM attachment_files f WHERE f.id = a.id)").fetchone()[0]
    for f in files:
        target = folder / "attachments" / re.sub(r"[^\w.-]", "_", f["ref"])
        target.mkdir(parents=True, exist_ok=True)
        clean = re.sub(r"[^\w. ()-]", "_", f["filename"])
        (target / f"{f['kind']}-{f['id'][:8]}-{clean}").write_bytes(bytes(f["data"]))
    counts["attachment files"] = len(files)
    import config
    from datetime import datetime
    (folder / "export_info.txt").write_text(
        f"Labuuh Cargo data export\nCompany: {db.get_setting('tenant_name')}\nBranch: {db.get_setting('branch_name')}\nProgram version: {config.APP_VERSION}\n"
        f"Exported: {datetime.now():%Y-%m-%d %H:%M:%S}\n\nOne CSV file per table; amounts are in minor units (cents). PIN verifiers are never exported.\n\n"
        + "\n".join(f"{table}: {n} rows" for table, n in counts.items()) + (f"\n\n{missing} attached file(s) are listed in attachments.csv but were not on this computer yet (connect it to the internet and sync to fetch them)." if missing else "") + "\n", encoding="utf-8")
    return counts
