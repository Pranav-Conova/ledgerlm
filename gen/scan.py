"""Turn a clean PDF page into something like a scanned one: a grey, slightly
rotated, blurred, noisy, JPEG-compressed image.

`level` runs from 0 (a good office scan) to 1 (a poor one).

A scan is used only if the OCR text still supports the label. Misread letters
are fine: the model can learn that NETFLlX is Netflix. A misread digit can't be
repaired from the page, so expecting the true one would teach guessing. See `relabel`.
"""
import io
import random
import re
from difflib import SequenceMatcher
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import pymupdf
from PIL import Image, ImageFilter

from ledgerlm.ocr import image_text
from ledgerlm.schema import TransactionRow

DPI = 200


def degrade(img: Image.Image, rng: random.Random, level: float) -> Image.Image:
    noise = np.random.default_rng(rng.getrandbits(32))
    paper = 255 - rng.uniform(0, 25) * level
    img = img.convert("L").rotate(rng.uniform(-0.8, 0.8) * level, resample=Image.Resampling.BICUBIC, fillcolor=255)
    img = img.filter(ImageFilter.GaussianBlur(rng.uniform(0.2, 0.4 + 0.7 * level)))
    a = np.asarray(img, dtype=np.float32) / 255
    ink = rng.uniform(0, 90) * level                      # faded print: black becomes grey
    a = ink + a * (paper - ink)
    shade = np.linspace(0, rng.uniform(-25, 25) * level, a.shape[1], dtype=np.float32)
    a = a + shade + noise.normal(0, 2 + 14 * level, a.shape).astype(np.float32)
    a[noise.random(a.shape) < 0.0008 * level] = 0         # specks of dust
    buf = io.BytesIO()
    Image.fromarray(a.clip(0, 255).astype(np.uint8)).save(buf, "JPEG", quality=int(90 - 45 * level))
    return Image.open(buf)


def scan_page(page: "pymupdf.Page", rng: random.Random, level: float, dpi: int = DPI) -> Image.Image:
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
    return degrade(Image.frombytes("L", (pix.width, pix.height), pix.samples), rng, level)


MONTH = "(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec|JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)"
FACT = re.compile(
    r"(?P<sign>[-(]?)[£$]?(?P<money>(?<![\d.,])\d[\d,]*\.\d\d)(?!\d)(?P<end>[)-]?(?: (?:OD|DR|CR|D)\b)?)"
    r"|(?P<date>\b\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?\b"
    rf"|\b\d{{1,2}}[ .]?{MONTH}(?: \d\d)?\b|\b{MONTH}[ .]?\d\d\b)"
    r"|(?P<year>\b20\d\d\b)")


def facts(text: str) -> List[str]:
    """Every amount (with its sign), date and year, in reading order.

    >>> facts("05 Jan  DD BT 12345  1,204.50 OD\\n(3.20)")
    ['05Jan', '1,204.50 OD', '(3.20)']
    """
    return ["".join(g for g in m.groups() if g) if m["money"] else re.sub(r"[ .]", "", m[0])
            for m in FACT.finditer(text)]


def _pieces(s: str) -> List[str]:
    return [x for x in re.split(r"[\s/-]+", s) if x]      # table cells wrap after - and /


def _swap_ids(row: TransactionRow, swaps: Dict[str, str]) -> Optional[TransactionRow]:
    """Rewrite misread IDs in the narration and reference the way the page now shows them."""
    raw, ref = row.raw_narration, row.reference_id
    for old, new in swaps.items():
        if old not in _pieces(raw):
            continue
        raw = raw.replace(old, new)
        if ref and ref in old:                             # "TRACE#:123" holds the reference "123"
            head, tail = old.split(ref, 1)
            if not (new.startswith(head) and new.endswith(tail)):
                return None
            ref = new[len(head):len(new) - len(tail)]
        elif ref and old in ref:
            return None
    if ref and (not ref.strip() or ref not in raw):
        return None
    return row.model_copy(update={"raw_narration": raw, "reference_id": ref})


def relabel(clean: str, scanned: str, rows: Sequence[TransactionRow]) -> Optional[List[TransactionRow]]:
    """The rows as the OCR text shows them, or None if the text no longer supports them.

    amounts, dates   must all survive, in the same order; so must account numbers in the label
    IDs, store nos.  a misread one is copied as misread: the true one can't be known
    words            the label keeps the correct spelling; at most 5% may be misread
    """
    if facts(clean) != facts(scanned):
        return None
    if any(r.account and scanned.count(r.account) != clean.count(r.account) for r in rows):
        return None                                        # a misread account heading
    seen = set(_pieces(scanned))
    pieces = [x for r in rows for x in _pieces(r.raw_narration)]
    missing = [x for x in pieces if x not in seen]
    extra = seen - set(_pieces(clean))                     # OCR tokens the clean page does not have
    swaps: Dict[str, str] = {}
    for x in missing:
        if any(c.isdigit() for c in x) and x not in swaps:
            # near-equal length: otherwise OCR glued on a neighbour or lost a part
            close = [y for y in extra if abs(len(x) - len(y)) <= 1 and SequenceMatcher(None, x, y, False).ratio() >= 0.75]
            if len(close) != 1:                            # lost, or we can't tell which it became
                return None
            swaps[x] = close[0]
    if len(set(swaps.values())) != len(swaps) or len(missing) - len(swaps) > 0.05 * len(pieces):
        return None
    out = [_swap_ids(r, swaps) for r in rows]
    return None if None in out else out


def scanned_text(page: "pymupdf.Page", clean: str, rows: Sequence[TransactionRow],
                 rng: random.Random) -> Optional[Tuple[str, List[TransactionRow], float]]:
    """(OCR text, rows as it shows them, level), or None if no attempt was readable."""
    level = rng.random()
    for _ in range(3):
        text = image_text(scan_page(page, rng, level), DPI)
        shown = relabel(clean, text, rows)
        if shown is not None:
            return text, shown, round(level, 2)
        level *= 0.5
    return None
