"""Turns a unittest output file into GitHub annotations, so the result can be read without opening the full log.

    python tools/ci_report.py output.txt "label"
"""
import re
import sys
from pathlib import Path


def esc(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def main() -> int:
    path, label = Path(sys.argv[1]), sys.argv[2]
    text = path.read_text(encoding="utf-8", errors="replace") if path.exists() else "(no output file)"
    summary = [line for line in text.splitlines() if re.match(r"^(Ran \d+ tests?|OK|FAILED)", line)]
    print(f"::notice title={label}::{esc(' | '.join(summary) or 'no summary line found')}")
    metrics = [line.strip() for line in text.splitlines() if line.strip().startswith("[metric]")]
    if metrics:
        print(f"::notice title={label} measurements::{esc(chr(10).join(metrics)[:12000])}")
    if not summary:   # the step was cut off (a hang): show the last test names that were reached
        print(f"::error title={label} did not finish::{esc(chr(10).join(text.splitlines()[-40:]))}")
    marker = text.find("\n======")
    if marker != -1:
        print(f"::error title={label} failures::{esc(text[marker:][:45000])}")
    elif "FAILED" in text or "Traceback" in text or "(no output file)" in text:
        print(f"::error title={label} output::{esc(text[-20000:])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
