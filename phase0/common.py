"""Helpers shared by the Phase 0 tests: a scratch folder and a results log for the Phase 0 report."""
import json
import os
import platform
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WORK = ROOT / "_work"
RESULTS = ROOT.parent / "docs" / "phase0-results.jsonl"


def scratch(name: str) -> Path:
    """An empty folder for one test. Always a NEW folder: Windows cannot delete a folder while any file in it is still open."""
    folder = WORK / f"{name}-{os.getpid()}-{time.time_ns()}"
    folder.mkdir(parents=True)
    return folder


def metric(test: str, name: str, value, unit: str = "") -> None:
    """Record a measured number. The Phase 0 report is written from this file."""
    RESULTS.parent.mkdir(exist_ok=True)
    line = {"test": test, "name": name, "value": value, "unit": unit,
            "platform": f"{platform.system()} {platform.release()} {platform.machine()}",
            "python": platform.python_version(), "at": time.strftime("%Y-%m-%d %H:%M:%S")}
    with open(RESULTS, "a", encoding="utf-8") as file:
        file.write(json.dumps(line) + "\n")
    print(f"  [metric] {test} {name} = {value} {unit}")
