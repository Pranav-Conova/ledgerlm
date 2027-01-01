"""PDF page -> layout-preserving plain text.

`page.get_text()` emits one text block per line in reading order, so a table row
becomes four separate lines (date, description, amount, balance) and the
columns are lost. This module rebuilds each visual line from word coordinates
and pads gaps with spaces, like `pdftotext -layout`. The model then sees rows as
rows and columns as aligned whitespace.

The same function runs on synthetic training PDFs and on real PDFs in
production, so the model trains on exactly the text it will be served.
"""
from typing import List, Sequence, Tuple

import pymupdf

# x0, y0, x1, y1, text
Word = Tuple[float, float, float, float, str]

CHAR_WIDTH = 4.5   # points per padded space; ~9pt sans average glyph width / 2
LINE_TOL = 3.0     # words whose vertical centres differ by <= this share a line

# Expand ligatures ("\ufb01" -> "fi"), or names in real PDFs come out with odd characters.
FLAGS = pymupdf.TEXTFLAGS_WORDS & ~pymupdf.TEXT_PRESERVE_LIGATURES


def _group_lines(words: Sequence[Word]) -> List[List[Word]]:
    lines: List[List[Word]] = []
    centres: List[float] = []
    for w in sorted(words, key=lambda w: ((w[1] + w[3]) / 2, w[0])):
        c = (w[1] + w[3]) / 2
        if centres and abs(c - centres[-1]) <= LINE_TOL:
            lines[-1].append(w)
        else:
            lines.append([w])
            centres.append(c)
    return lines


def words_to_text(words: Sequence[Word], left: float = 0.0) -> str:
    """Lay words out on a character grid.

    >>> words_to_text([(0, 0, 20, 10, "01/03"), (100, 0, 130, 10, "5.25"),
    ...                (0, 20, 20, 30, "01/04"), (24, 20, 40, 30, "ATM")])
    '01/03                 5.25\\n01/04 ATM'
    """
    out = []
    for line in _group_lines(words):
        line.sort(key=lambda w: w[0])
        text, prev_x1 = "", None
        for x0, _, x1, _, t in line:
            if prev_x1 is not None and x0 - prev_x1 < 2 * CHAR_WIDTH:
                text += " " + t          # same phrase: one space, not grid padding
            else:
                col = int(round((x0 - left) / CHAR_WIDTH))
                text += " " * max(1 if text else 0, col - len(text)) + t
            prev_x1 = x1
        out.append(text.rstrip())
    return "\n".join(out)


def _upright_words(page: "pymupdf.Page") -> List[Word]:
    """Words of the page without watermarks and sideways margin notes.

    Rotated text has no row of its own, so its words would land inside
    transaction rows ("20 Sep SYNTHETIC Chats"). If most of the page is rotated,
    the page itself is sideways, so everything is kept.
    """
    tp = page.get_textpage(flags=FLAGS)
    words = page.get_text("words", textpage=tp)
    rotated = {
        (block["number"], i)
        for block in page.get_text("dict", textpage=tp)["blocks"]
        for i, line in enumerate(block.get("lines", []))
        if line["dir"][0] < 0.99
    }
    upright = [w for w in words if (w[5], w[6]) not in rotated]
    # A page holding only a watermark is blank: compare lines, not words.
    lines = {(w[5], w[6]) for w in words}
    if len(rotated & lines) > max(2, len(lines) // 2):
        upright = words
    return [tuple(w[:5]) for w in upright]


def page_text(page: "pymupdf.Page") -> str:
    words = _upright_words(page)
    if not words:
        return ""
    left = min(w[0] for w in words)
    return words_to_text(words, left=left)


def pdf_pages_text(pdf: bytes) -> List[str]:
    with pymupdf.open("pdf", pdf) as doc:
        return [page_text(p) for p in doc]
