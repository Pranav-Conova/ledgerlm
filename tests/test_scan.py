import random

import pymupdf
import pytest

from gen.build import build_statement
from gen.scan import facts, relabel, scan_page
from ledgerlm.ocr import find_tesseract, image_text
from ledgerlm.schema import StatementChunkOutput, TransactionRow

needs_ocr = pytest.mark.skipif(not find_tesseract(), reason="Tesseract is not installed")

CLEAN = "01/05  ACME PAY WEB ID: AB0C5D  -12.50  100.00\n01/06  CHECK 1234  -7.00  93.00"


def _row(raw, ref, debit):
    return TransactionRow(date="2025-01-05", raw_narration=raw, clean_merchant="", payment_mode="ACH",
                          reference_id=ref, debit=debit, credit=0, running_balance=None, category="Other")


ROWS = [_row("ACME PAY WEB ID: AB0C5D", "AB0C5D", 12.5), _row("CHECK 1234", "1234", 7)]


def test_clean_text_keeps_the_label():
    assert relabel(CLEAN, CLEAN, ROWS) == ROWS


def test_misread_id_is_copied_as_shown():
    out = relabel(CLEAN, CLEAN.replace("AB0C5D", "ABOC5D"), ROWS)
    assert out[0].reference_id == "ABOC5D" and out[0].raw_narration == "ACME PAY WEB ID: ABOC5D"
    assert out[1] == ROWS[1]


@pytest.mark.parametrize("old, new", [
    ("-12.50", "-12.60"),       # wrong amount
    ("-12.50", "12.50"),        # lost sign
    ("01/06", "01/08"),         # wrong date
    ("93.00", ""),              # lost balance
    ("AB0C5D", ""),             # lost ID
    ("AB0C5D", "AB0C5D.WEB"),   # ID glued to another word
    ("ACME PAY WEB ID:", "a b c d"),    # too many words lost
])
def test_unreadable_scan_is_rejected(old, new):
    assert relabel(CLEAN, CLEAN.replace(old, new), ROWS) is None


def test_swapped_rows_are_rejected():
    assert relabel(CLEAN, "\n".join(reversed(CLEAN.splitlines())), ROWS) is None


@needs_ocr
def test_tilted_page_keeps_amounts_on_their_rows():
    pdf, pairs, _ = build_statement("us_harborview", 1)
    img = scan_page(pymupdf.open("pdf", pdf)[0], random.Random(0), 0.0).rotate(0.6, fillcolor=255)
    want, got = facts(pairs[0]["input"]), facts(image_text(img, 200))
    assert sum(x in got for x in want) >= 0.9 * len(want)
    order = [x for x in got if x in want]
    assert order[:5] == [x for x in want if x in got][:5]


@needs_ocr
def test_scanned_pairs_differ_only_where_the_page_does():
    _, clean, stmt = build_statement("us_redstone", 2)
    _, scans, stmt2 = build_statement("us_redstone", 2, 1.0)
    assert stmt == stmt2 and len(clean) == len(scans)
    assert any(p["scan"] is not None for p in scans)
    for c, s in zip(clean, scans):
        if s["scan"] is None:
            assert s["input"] == c["input"] and s["target"] == c["target"]
            continue
        StatementChunkOutput(**s["target"])
        assert facts(s["input"]) == facts(c["input"])
        for a, b in zip(c["target"]["transactions"], s["target"]["transactions"]):
            same = lambda r: {k: v for k, v in r.items() if k not in ("raw_narration", "reference_id")}
            assert same(a) == same(b)
            assert b["reference_id"] is None or b["reference_id"] in s["input"]


def test_misread_account_number_rejects_the_scan():
    clean = "SAVINGS - 5550017\n" + CLEAN
    rows = [r.model_copy(update={"account": "5550017"}) for r in ROWS]
    assert relabel(clean, clean, rows) == rows
    assert relabel(clean, clean.replace("5550017", "5550O17"), rows) is None
