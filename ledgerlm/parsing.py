"""Deterministic parsers for the messy strings found in bank statements.

These are used in three places:
  - Phase 2 generator: to check that rendered text round-trips back to the truth.
  - Phase 3 evaluation: to normalize model output before comparing to ground truth.
  - Phase 6 pipeline: fallback parsing and sanity checks.
"""
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Optional

# Digit grouping styles. Validating the grouping (not just stripping commas)
# catches garbage like "1,2,3" or a column bleed like "45,67,8".
_PLAIN = r"\d+"
_WESTERN = r"\d{1,3}(?:,\d{3})+"          # 1,452,305
_LAKH = r"\d{1,2}(?:,\d{2})*,\d{3}"        # 14,52,305  /  1,45,230
_NUMBER = re.compile(rf"^(?:{_WESTERN}|{_LAKH}|{_PLAIN})(?:\.\d+)?$")

_CURRENCY = re.compile(r"(?i)^(?:rs\.?|inr|₹|\$|usd|£|gbp|€|eur)\s*")
_EMPTY = {"", "-", "--", "—", "nil", "n/a"}


def parse_amount(text: Optional[str]) -> Optional[Decimal]:
    """Parse an amount string into a signed Decimal.

    Negative (money out) when written as: leading '-', trailing 'Dr'/'DR',
    or parentheses '(450.00)'. Positive otherwise ('+', 'Cr', or nothing).
    Returns None for empty cells.

    >>> parse_amount("Rs. 1,45,230.50")
    Decimal('145230.50')
    >>> parse_amount("450.00 Dr")
    Decimal('-450.00')
    """
    if text is None:
        return None
    s = text.strip()
    if s.lower() in _EMPTY:
        return None

    negative = False
    if s.startswith("(") and s.endswith(")"):
        negative, s = True, s[1:-1].strip()

    m = re.search(r"(?i)\s*(dr|cr)\.?$", s)
    if m:
        negative = negative or m.group(1).lower() == "dr"
        s = s[: m.start()].strip()

    # Note: `s[:1] in "+-"` would be wrong: "" in "+-" is True for an empty s.
    if s and s[0] in "+-":
        negative = negative or s[0] == "-"
        s = s[1:].strip()

    s = _CURRENCY.sub("", s).strip()
    if s and s[0] in "+-":  # sign after currency: "Rs. -450.00"
        negative = negative or s[0] == "-"
        s = s[1:].strip()

    if not _NUMBER.match(s):
        raise ValueError(f"not a valid amount: {text!r}")
    try:
        value = Decimal(s.replace(",", ""))
    except InvalidOperation as e:  # pragma: no cover - regex should prevent this
        raise ValueError(f"not a valid amount: {text!r}") from e
    return -value if negative else value


# Order matters only for documentation; formats are mutually exclusive by shape,
# except the day-first / month-first numeric pair, controlled by `dayfirst`.
_DAYFIRST_FORMATS = ["%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%d-%m-%y"]
_MONTHFIRST_FORMATS = ["%m/%d/%Y", "%m-%d-%Y", "%m/%d/%y"]
_NAMED_FORMATS = ["%d-%b-%y", "%d-%b-%Y", "%d %b %Y", "%d %b %y", "%d %B %Y", "%Y-%m-%d"]


def parse_date(text: str, dayfirst: bool = True) -> date:
    """Parse a statement date into a `date`.

    Any trailing time ("01-01-2024 11:30:55", "01/01/2024 12:12:52 PM") is dropped.
    `dayfirst` resolves numeric ambiguity: "03/04/2024" is 3 April when True
    (India, UK), 4 March when False (US).

    >>> parse_date("15-Mar-24")
    datetime.date(2024, 3, 15)
    """
    s = text.strip()
    s = re.sub(r"\s+\d{1,2}:\d{2}(?::\d{2})?(?:\s*[AaPp][Mm])?$", "", s)  # strip time
    numeric = _DAYFIRST_FORMATS if dayfirst else _MONTHFIRST_FORMATS
    for fmt in _NAMED_FORMATS + numeric:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unrecognized date: {text!r}")


def to_iso(text: str, dayfirst: bool = True) -> str:
    return parse_date(text, dayfirst=dayfirst).isoformat()
