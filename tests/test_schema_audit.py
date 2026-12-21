from decimal import Decimal

import pytest
from pydantic import ValidationError

from ledgerlm.audit import audit_rows, dec
from ledgerlm.schema import StatementChunkOutput, TransactionRow, chunk_json_schema


def row(debit=0.0, credit=0.0, bal=0.0, **kw):
    base = dict(
        date="2024-01-01",
        raw_narration="SQ *BLUE BOTTLE COFFEE OAKLAND CA",
        clean_merchant="Blue Bottle Coffee",
        payment_mode="CARD",
        category="Food_Dining",
        debit=debit,
        credit=credit,
        running_balance=bal,
    )
    base.update(kw)
    return TransactionRow(**base)


# ---------- schema ----------

def test_valid_row():
    r = row(debit=450.0, bal=1000.0)
    assert r.reference_id is None and r.tax_deductible_flag is False


@pytest.mark.parametrize(
    "bad",
    [
        {"date": "01/01/2024"},          # not ISO
        {"date": "2024-02-31"},          # ISO shape, but no such day
        {"date": "2023-02-29"},          # not a leap year
        {"payment_mode": "PAYTM"},       # not in enum
        {"category": "UPI_P2P_Transfer"}, # removed in US/UK pivot
        {"debit": -5.0},                 # negative amount
        {"raw_narration": ""},           # empty narration
        {"surprise_field": 1},           # extra key forbidden
        {"debit": 10.0, "credit": 10.0}, # both sides
    ],
)
def test_invalid_rows(bad):
    with pytest.raises(ValidationError):
        row(**bad)


def test_leap_day_ok():
    assert row(date="2024-02-29").date == "2024-02-29"


def test_chunk_parses_from_json():
    js = '{"transactions": [{"date": "2024-01-01", "raw_narration": "x", "clean_merchant": "x",' \
         ' "payment_mode": "CASH", "debit": 100, "credit": 0, "running_balance": 900,' \
         ' "category": "ATM_Cash"}]}'
    out = StatementChunkOutput.model_validate_json(js)
    assert out.transactions[0].debit == 100


def test_json_schema_is_strict():
    s = chunk_json_schema()
    row_schema = s["$defs"]["TransactionRow"]
    assert row_schema["additionalProperties"] is False
    assert "Food_Dining" in row_schema["properties"]["category"]["enum"]


# ---------- audit ----------

def test_dec_from_float_is_exact():
    assert dec(0.1) == Decimal("0.1")


def test_audit_clean_chain():
    rows = [row(credit=6086.63, bal=65218.35), row(debit=23702.04, bal=41516.31)]
    res = audit_rows(rows, opening_balance=59131.72, closing_balance=41516.31)
    assert res.reconciled and res.mismatches == [] and res.closing_ok
    assert res.last_balance == Decimal("41516.31")


def test_audit_catches_real_agami_bug():
    # Rows 18-20 of AgamiAI type1_00001: row 20's balance was computed as if row 19 never happened.
    rows = [
        row(debit=742.40, bal=29948.69),
        row(debit=1347.60, bal=20386.59),
        row(credit=3103.69, bal=33052.38),
    ]
    res = audit_rows(rows, opening_balance=30691.09)
    assert [m.index for m in res.mismatches] == [1, 2]
    assert res.mismatches[0].expected == Decimal("28601.09")
    assert not res.reconciled


def test_audit_single_digit_slip_reported_once():
    # Model misreads 450.00 as 45.00 on the middle row. Because the audit continues from the
    # printed balance, only that row is flagged, not every row after it.
    rows = [row(debit=100, bal=900), row(debit=45, bal=450), row(credit=50, bal=500)]
    res = audit_rows(rows, opening_balance=1000)
    assert [m.index for m in res.mismatches] == [1]
    assert res.mismatches[0].delta == Decimal("-405")


def test_audit_carries_across_chunks():
    chunk1 = [row(debit=100, bal=900)]
    chunk2 = [row(credit=100, bal=1000)]
    r1 = audit_rows(chunk1, opening_balance=1000)
    r2 = audit_rows(chunk2, opening_balance=r1.last_balance, closing_balance=1000)
    assert r1.reconciled and r2.reconciled


def test_audit_tolerance_boundary():
    assert audit_rows([row(debit=100, bal=900.01)], 1000).reconciled       # off by exactly 0.01: ok
    assert not audit_rows([row(debit=100, bal=900.02)], 1000).reconciled   # off by 0.02: flagged


def test_closing_balance_mismatch():
    res = audit_rows([row(debit=100, bal=900)], 1000, closing_balance=850)
    assert res.mismatches == [] and res.closing_ok is False and not res.reconciled


def _enum(field):
    return chunk_json_schema()["$defs"]["TransactionRow"]["properties"][field]["enum"]


def test_categories_cover_dodatathings_labels():
    cats = set(_enum("category"))
    assert len(cats) == 21 and "UPI_P2P_Transfer" not in cats
    # every DoDataThings US label must have a home
    dodatathings_map = {
        "Education": "Education", "Entertainment": "Entertainment", "Fees": "Bank_Fees",
        "Groceries": "Groceries", "Healthcare": "Healthcare_Medical", "Income": "Salary_Income",
        "Insurance": "Insurance", "Mortgage": "Rent_Mortgage", "Personal Care": "Personal_Care",
        "Rent": "Rent_Mortgage", "Restaurants": "Food_Dining", "Shopping": "Shopping_Retail",
        "Subscription": "Subscriptions", "Transfer": "Transfer", "Transportation": "Transport",
        "Travel": "Travel", "Utilities": "Utilities_Bills",
    }
    assert set(dodatathings_map.values()) <= cats


@pytest.mark.parametrize("mode", ["ZELLE", "CHECK", "DIRECT_DEBIT", "STANDING_ORDER",
                                  "FASTER_PAYMENT", "BACS", "UPI"])
def test_us_uk_india_payment_modes(mode):
    assert row(payment_mode=mode).payment_mode == mode


def test_cheque_spelling_rejected():
    # one term per thing: the enum uses US "CHECK"; UK "cheque" narrations map to it
    with pytest.raises(ValidationError):
        row(payment_mode="CHEQUE")


# ---------- optional running balance ----------

def test_balance_null_allowed_but_key_required():
    assert row(debit=5, bal=None).running_balance is None
    js = ('{"transactions": [{"date": "2024-01-01", "raw_narration": "x", "clean_merchant": "x",'
          ' "payment_mode": "CASH", "debit": 100, "credit": 0, "category": "ATM_Cash"}]}')
    with pytest.raises(ValidationError):            # omitted key is an error, null is not
        StatementChunkOutput.model_validate_json(js)
    rb = chunk_json_schema()["$defs"]["TransactionRow"]
    assert "running_balance" in rb["required"]


def test_audit_end_of_day_balances():
    # HSBC style: balance printed only on the day's last row. The printed row
    # checks every amount since the previous printed balance.
    rows = [row(debit=10, bal=None), row(debit=20, bal=None), row(credit=5, bal=975)]
    res = audit_rows(rows, opening_balance=1000)
    assert res.reconciled and res.verified and res.checked == 1
    assert res.last_balance == Decimal("975")


def test_audit_catches_misread_amount_before_printed_balance():
    rows = [row(debit=10, bal=None), row(debit=2, bal=None), row(credit=5, bal=975)]  # 20 read as 2
    res = audit_rows(rows, opening_balance=1000)
    assert [m.index for m in res.mismatches] == [2]
    assert res.mismatches[0].expected == Decimal("993")


def test_audit_no_balances_needs_closing():
    rows = [row(debit=10, bal=None), row(credit=30, bal=None)]
    unverified = audit_rows(rows, opening_balance=100)
    assert unverified.reconciled and not unverified.verified and unverified.checked == 0
    assert unverified.last_balance == Decimal("120")      # carried for the next chunk
    assert audit_rows(rows, 100, closing_balance=120).verified
    assert not audit_rows(rows, 100, closing_balance=125).reconciled
