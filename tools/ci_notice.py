"""Publishes a text file as a GitHub annotation, so a result can be read without opening the full log.   python tools/ci_notice.py "title" file [error]"""
import sys
from pathlib import Path

esc = lambda s: s.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")  # noqa: E731
path = Path(sys.argv[2])
text = path.read_text(encoding="utf-8", errors="replace").strip() if path.exists() else "(no output)"
print(f"::{'error' if len(sys.argv) > 3 else 'notice'} title={sys.argv[1]}::{esc(text[:20000])}")
