"""The backup files on this computer, for the Restore screen."""
from datetime import datetime
from pathlib import Path

KINDS = {"hourly": "Hourly", "daily": "Daily", "before-upgrade": "Before an upgrade", "before-restore": "Safety copy before a restore"}


def list_backups(folder) -> list:
    """Newest first: [{'path', 'name', 'kind', 'label', 'when', 'size_mb'}]."""
    found = []
    for path in Path(folder).glob("*.db"):
        kind = next((k for k in sorted(KINDS, key=len, reverse=True) if path.name.startswith(k + "-")), "other")
        try:
            when = datetime.fromtimestamp(path.stat().st_mtime)
        except OSError:
            continue
        found.append({"path": path, "name": path.name, "kind": kind, "label": KINDS.get(kind, "Backup"), "when": when, "size_mb": round(path.stat().st_size / 1_000_000, 1)})
    return sorted(found, key=lambda b: b["when"], reverse=True)
