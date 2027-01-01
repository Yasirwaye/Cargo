"""Zero-typing first run. The person who installs the program puts a small file called enrol.json beside it (or in the data folder):

    {"server": "https://...", "code": "ABCD-EFGH-JKLM", "label": "Counter 1"}

On the first start the program reads it and connects itself. The code is one-time, so the file is removed from the data folder once it has been used."""
import json
import os
import re
import sys
from pathlib import Path

CODE = re.compile(r"\b([A-Za-z0-9]{4}-[A-Za-z0-9]{4}-[A-Za-z0-9]{4})\b")
NAME = "enrol.json"


def search_folders(data_dir: Path) -> list:
    folders = [Path(data_dir)]
    if getattr(sys, "frozen", False):
        folders.append(Path(sys.executable).parent)
    folders += [Path.home() / ".labuuh_cargo"]
    if os.environ.get("PROGRAMDATA"):
        folders.append(Path(os.environ["PROGRAMDATA"]) / "LabuuhCargo")
    return folders


def find(data_dir: Path):
    """(path, {"server","code","label"}) of the first usable provisioning file, or (None, {})."""
    for folder in search_folders(data_dir):
        path = folder / NAME
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        found = CODE.search(str(data.get("code", "")))
        server = str(data.get("server", "")).strip()
        if isinstance(data, dict) and found and server.startswith("http"):
            return path, {"server": server, "code": found.group(1).upper(), "label": str(data.get("label", "")).strip()}
    return None, {}


def used(path) -> None:
    """A one-time code cannot be used again: take the file away (best effort; the installer folder may be read-only)."""
    try:
        Path(path).unlink()
    except OSError:
        pass


def write(folder: Path, server: str, code: str, label: str = "") -> Path:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / NAME
    path.write_text(json.dumps({"server": server.rstrip("/"), "code": code, "label": label}, indent=2), encoding="utf-8")
    return path
