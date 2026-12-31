"""Scanned page image -> layout-preserving text, using the Tesseract program.

Words go through the same `words_to_text` grid as born-digital PDFs, so the
model sees one text format whichever way the page arrived. Synthetic scans and
real customer scans both use this function.
"""
import io
import os
import shutil
import subprocess
from pathlib import Path
from statistics import median
from typing import Dict, List, Optional

from PIL import Image

from .extract import Word, words_to_text


def find_tesseract() -> Optional[str]:
    """TESSERACT_CMD, then PATH, then the default Windows folder."""
    default = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
    return os.environ.get("TESSERACT_CMD") or shutil.which("tesseract") or (str(default) if default.exists() else None)


def ocr_words(img: Image.Image, dpi: int) -> List[Word]:
    exe = find_tesseract()
    if not exe:
        raise RuntimeError("Tesseract is not installed (or set TESSERACT_CMD)")
    buf = io.BytesIO()
    img.convert("L").save(buf, "PPM")             # uncompressed: faster than PNG
    # psm 6 = one uniform block. The default splits a table into columns and loses the rows.
    # One thread each: callers run many pages at once.
    out = subprocess.run([exe, "-", "-", "--psm", "6", "--dpi", str(dpi), "-l", "eng", "tsv"],
                         input=buf.getvalue(), capture_output=True, check=True,
                         env={**os.environ, "OMP_THREAD_LIMIT": "1"}).stdout.decode("utf8")
    k = 72 / dpi                                     # pixels -> PDF points
    words: List[Word] = []
    lines: Dict[tuple, List[Word]] = {}              # Tesseract's own line grouping, used for the slope
    for ln in out.splitlines()[1:]:
        f = ln.split("\t")
        if f[0] == "5" and f[11].strip():            # level 5 = word
            x, y, w, h = (int(v) * k for v in f[6:10])
            words.append((x, y, x + w, y + h, f[11].strip()))
            lines.setdefault(tuple(f[1:5]), []).append(words[-1])
    return deskew(words, list(lines.values()))


def deskew(words: List[Word], lines: List[List[Word]]) -> List[Word]:
    """Undo a small page rotation. On a page tilted by 0.5 degrees the balance
    sits 4 points off its description, which would land it on another row.

    >>> tilted = [(0, 0, 10, 8, "a"), (400, 4, 410, 12, "b")]
    >>> [round(w[1], 1) for w in deskew(tilted, [tilted])]
    [0.0, 0.0]
    """
    mid = lambda w: (w[1] + w[3]) / 2
    slopes = [(mid(l[-1]) - mid(l[0])) / (l[-1][0] - l[0][0]) for l in lines if l[-1][0] - l[0][0] > 150]
    m = median(slopes) if slopes else 0.0
    return [(x0, y0 - m * x0, x1, y1 - m * x0, t) for x0, y0, x1, y1, t in words]


def image_text(img: Image.Image, dpi: int) -> str:
    words = ocr_words(img, dpi)
    return words_to_text(words, left=min(w[0] for w in words)) if words else ""
