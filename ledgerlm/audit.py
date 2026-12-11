"""Running-balance audit: the accounting invariant that checks model output.

    balance[i] == balance[i-1] - debit[i] + credit[i]      (within 0.01)

Works chunk by chunk: `audit_rows` takes the balance carried in from the
previous chunk, so a statement split into 25-row chunks is checked across the
chunk boundaries too.
"""
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Iterable, List, Optional, Union

from .schema import TransactionRow

TOLERANCE = Decimal("0.01")
Number = Union[int, float, str, Decimal]


def dec(x: Optional[Number]) -> Decimal:
    """Exact Decimal from any number. Goes through str() so a float like
    0.1 becomes Decimal('0.1'), not Decimal('0.1000000000000000055511...')."""
    if x is None:
        return Decimal("0")
    if isinstance(x, Decimal):
        return x
    return Decimal(str(x))


@dataclass
class Mismatch:
    index: int           # row index within the rows passed in
    expected: Decimal    # what the previous balance and this row's amounts imply
    actual: Decimal      # the balance printed / emitted on this row

    @property
    def delta(self) -> Decimal:
        return self.actual - self.expected


@dataclass
class AuditResult:
    rows: int
    mismatches: List[Mismatch] = field(default_factory=list)
    last_balance: Optional[Decimal] = None   # carry into the next chunk
    closing_ok: Optional[bool] = None        # set when a closing balance is given

    @property
    def reconciled(self) -> bool:
        return not self.mismatches and self.closing_ok is not False


def audit_rows(
    rows: Iterable[TransactionRow],
    opening_balance: Number,
    closing_balance: Optional[Number] = None,
) -> AuditResult:
    prev = dec(opening_balance)
    result = AuditResult(rows=0)
    for i, row in enumerate(rows):
        expected = prev - dec(row.debit) + dec(row.credit)
        actual = dec(row.running_balance)
        if abs(expected - actual) > TOLERANCE:
            result.mismatches.append(Mismatch(i, expected, actual))
        # Continue from the *printed* balance, so one bad row is reported once
        # instead of poisoning every row after it.
        prev = actual
        result.rows += 1
    result.last_balance = prev
    if closing_balance is not None:
        result.closing_ok = abs(prev - dec(closing_balance)) <= TOLERANCE
    return result
