"""The hand-labelled outside test set, and the checks that guard it."""
import pymupdf
import pytest

from eval import outside
from ledgerlm.extract import page_text

TEXT = """Date  Details          Out     In    Balance
01/02  Coffee Shop      4.50         95.50
       REF 123                0.00
02/02  Pay                    10.00  105.50
Total                  4.50   10.00"""


def row(**kw):
    base = dict(date="2025-02-01", raw_narration="Coffee Shop REF 123", clean_merchant="Coffee Shop",
                payment_mode="OTHER", debit=4.5, running_balance=95.5, category="Food_Dining")
    return outside.TransactionRow(**{**base, **kw})


PAY = dict(date="2025-02-02", raw_narration="Pay", debit=0, credit=10, running_balance=105.5)


def test_check_page_accepts_right_labels():
    outside.check_page(TEXT, [row(), row(**PAY)])


@pytest.mark.parametrize("bad", [
    {"debit": 4.05},                               # wrong amount
    {"running_balance": 105.5},                    # balance of the next row
    {"running_balance": None},                     # printed, but labelled as not printed
    {"raw_narration": "Coffee Shop REF 124"},      # misread word
    {"raw_narration": "Coffee REF 123"},           # word left out
    {"date": "2025-02-03"},                        # wrong day
])
def test_check_page_rejects_wrong_labels(bad):
    with pytest.raises(outside.LabelError):
        outside.check_page(TEXT, [row(**bad)])


def test_labels_file_is_valid():
    labels = outside.read_labels()
    assert len(labels) == sum(a[0] for s in outside.STATEMENTS.values() for a in s["accounts"]) == 99


def test_accepted_answer_must_be_legal(tmp_path):
    lines = outside.LABELS.read_text(encoding="utf-8-sig").splitlines()
    bad = tmp_path / "bad.csv"
    bad.write_text(lines[0] + "\n" + lines[1].rstrip(",") + ",category=Snacks\n", encoding="utf-8")
    with pytest.raises(outside.LabelError):
        outside.read_labels(bad)


@pytest.mark.skipif(not (outside.PDF_DIR / "bsb-005-statement.pdf").exists(),
                    reason="run python -m eval.outside --fetch")
def test_labels_match_the_pdfs():
    pairs = outside.load()
    assert len(pairs) == 17
    assert all(w not in p["input"] for p in pairs for w in ("SYNTHETIC", "BENCHMARK"))   # watermark
    assert [p["id"] for p in pairs if not p["year_on_page"]] == ["bsb-003-p2"]


def _page(draw):
    doc = pymupdf.open()
    page = doc.new_page()
    draw(page)
    return page_text(page)


def test_extractor_drops_watermark_and_margin_text():
    def draw(page):
        for i in range(5):
            page.insert_text((50, 100 + 20 * i), f"0{i + 1}/03 SHOP {i}.99")
        page.insert_text((40, 300), "MARGIN NOTE", rotate=90)
        centre = pymupdf.Point(100, 140)
        page.insert_text(centre, "WATERMARK", morph=(centre, pymupdf.Matrix(45)))
    text = _page(draw)
    assert text.splitlines() == [f"0{i + 1}/03 SHOP {i}.99" for i in range(5)]


def test_extractor_keeps_a_page_that_is_sideways():
    text = _page(lambda page: [page.insert_text((50 + 20 * i, 400), f"ROW{i}", rotate=90) for i in range(5)])
    assert all(f"ROW{i}" in text for i in range(5))
