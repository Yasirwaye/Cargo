"""Prints the page count and page sizes (in mm) of PDF files.   python tools/pdf_info.py file.pdf ..."""
import sys
from pathlib import Path

from pypdf import PdfReader

for name in sys.argv[1:]:
    path = Path(name)
    if not path.exists():
        print(f"{path.name}: NOT CREATED")
        continue
    reader = PdfReader(str(path))
    sizes = {(round(float(p.mediabox.width) / 72 * 25.4, 1), round(float(p.mediabox.height) / 72 * 25.4, 1)) for p in reader.pages}
    print(f"{path.name}: {len(reader.pages)} pages, sizes in mm {sorted(sizes)}, {path.stat().st_size} bytes")
