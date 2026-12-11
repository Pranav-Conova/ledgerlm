from datetime import date
from decimal import Decimal

import pytest

from ledgerlm.parsing import parse_amount, parse_date, to_iso


@pytest.mark.parametrize(
    "text, expected",
    [
        # grouping styles
        ("145230.50", "145230.50"),
        ("145,230.50", "145230.50"),          # western
        ("1,45,230.50", "145230.50"),         # lakh
        ("12,34,56,789.00", "123456789.00"),  # crore in lakh style
        ("1,234,567.89", "1234567.89"),
        ("999", "999"),
        # currency prefixes (real AgamiAI output: "Rs. 6,086.63")
        ("Rs. 6,086.63", "6086.63"),
        ("Rs.6,086.63", "6086.63"),
        ("INR 500.00", "500.00"),
        ("₹ 1,200.00", "1200.00"),
        # signs
        ("-450.00", "-450.00"),
        ("+50,000.00", "50000.00"),
        ("450.00 Dr", "-450.00"),
        ("450.00 DR", "-450.00"),
        ("450.00Dr", "-450.00"),
        ("450.00 Cr", "450.00"),
        ("450.00 Cr.", "450.00"),
        ("(450.00)", "-450.00"),
        ("Rs. -450.00", "-450.00"),
    ],
)
def test_parse_amount(text, expected):
    assert parse_amount(text) == Decimal(expected)


@pytest.mark.parametrize("text", [None, "", "  ", "-", "--", "nil", "N/A"])
def test_parse_amount_empty_cell(text):
    assert parse_amount(text) is None


@pytest.mark.parametrize(
    "text",
    [
        "1,2,3",        # nonsense grouping
        "45,67,8",      # column bleed
        "12,3456.00",   # neither western nor lakh
        "abc",
        "Rs.",
        "1.2.3",
        "+",
    ],
)
def test_parse_amount_rejects_garbage(text):
    with pytest.raises(ValueError):
        parse_amount(text)


def test_parse_amount_keeps_exact_decimal():
    # 0.1 + 0.2 must be exactly 0.3 after parsing; floats would give 0.30000000000000004
    assert parse_amount("0.10") + parse_amount("0.20") == Decimal("0.30")


@pytest.mark.parametrize(
    "text, expected",
    [
        ("01/01/2024", date(2024, 1, 1)),
        ("15-03-2024", date(2024, 3, 15)),
        ("15.03.2024", date(2024, 3, 15)),
        ("15-Mar-24", date(2024, 3, 15)),
        ("15-MAR-2024", date(2024, 3, 15)),
        ("01 Jan 2024", date(2024, 1, 1)),
        ("01 January 2024", date(2024, 1, 1)),
        ("2024-03-15", date(2024, 3, 15)),
        # time suffixes seen in AgamiAI PDFs
        ("01-01-2024 11:30:55", date(2024, 1, 1)),
        ("01/01/2024 12:12:52 PM", date(2024, 1, 1)),
    ],
)
def test_parse_date(text, expected):
    assert parse_date(text) == expected


def test_parse_date_ambiguity_is_explicit():
    assert parse_date("03/04/2024", dayfirst=True) == date(2024, 4, 3)
    assert parse_date("03/04/2024", dayfirst=False) == date(2024, 3, 4)


def test_parse_date_rejects_impossible():
    with pytest.raises(ValueError):
        parse_date("31/02/2024")      # no 31st of February
    with pytest.raises(ValueError):
        parse_date("13/25/2024")      # month 25 either way


def test_to_iso():
    assert to_iso("15-Mar-24") == "2024-03-15"
