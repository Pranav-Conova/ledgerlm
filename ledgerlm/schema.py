"""The output contract: what the model must emit for every 25-row chunk.

Design notes:
- Amounts are `float` here because this schema is also the JSON grammar the model
  decodes against (Phase 5), and JSON only has one number type. All arithmetic on
  these values happens in `audit.py` using Decimal, never on floats directly.
- `extra="forbid"` turns into `"additionalProperties": false` in the JSON schema,
  so constrained decoding cannot invent extra keys.
"""
from datetime import date as _date
from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# Region-neutral categories (2026-12-15 pivot: US/UK first, India secondary).
# 16 of the 17 DoDataThings US labels map 1:1; only "Income" is split (salary vs other).
CategoryEnum = Literal[
    "Salary_Income",       # payroll, wages (US "PAYROLL", UK "BGC ... SALARY")
    "Other_Income",        # client payments, refunds, interest earned, benefits
    "Transfer",            # own-account moves and person-to-person (Zelle, Venmo, FPS to a person)
    "Rent_Mortgage",
    "Groceries",
    "Food_Dining",         # restaurants, cafes, takeaway, delivery apps
    "Shopping_Retail",
    "Utilities_Bills",     # energy, water, phone, internet, UK council tax goes to Tax_Government
    "Transport",           # fuel, transit, rideshare, parking, tolls
    "Travel",              # flights, hotels, car hire
    "Subscriptions",       # software, streaming, memberships
    "Healthcare_Medical",
    "Insurance",
    "Loan_Repayment",      # personal/auto/student loans, credit card bill payments
    "Bank_Fees",           # account fees, overdraft, interest charged, FX fees
    "Tax_Government",      # IRS, HMRC, council tax, DMV, TV licence
    "ATM_Cash",
    "Entertainment",
    "Education",
    "Personal_Care",
    "Other",
]

# The payment rail the narration shows, not the app on top of it: a PayPal
# pull from a checking account is ACH, a PayPal card charge is CARD.
PaymentModeEnum = Literal[
    # shared
    "CARD", "CASH", "INTERNAL_TRANSFER", "OTHER",
    # US
    "ACH", "WIRE", "ZELLE", "CHECK",
    # UK
    "DIRECT_DEBIT", "STANDING_ORDER", "FASTER_PAYMENT", "BACS", "CHAPS",
    # India (secondary market)
    "UPI", "NEFT", "RTGS", "IMPS",
]

ISO_DATE = r"^\d{4}-\d{2}-\d{2}$"


class TransactionRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # First, because it comes from the heading above the row, not from the row.
    # Null on a page that lists one account: repeating it on 25 rows would only cost tokens.
    account: Optional[str] = Field(
        None, min_length=1,
        description="Account number as printed in the heading above this row, only if the page lists "
                    "transactions of more than one account; otherwise null",
    )
    date: str = Field(..., pattern=ISO_DATE, description="Normalized ISO-8601 date YYYY-MM-DD")
    raw_narration: str = Field(..., min_length=1, description="Stitched single-line original narration")
    clean_merchant: str = Field(..., description="Normalized counterparty or merchant name")
    payment_mode: PaymentModeEnum
    reference_id: Optional[str] = Field(None, description="Check number, ACH trace/PPD ID, FPS/DD reference, or UTR/UPI ref")
    debit: float = Field(0.0, ge=0.0, description="Withdrawal amount (0.0 if credit)")
    credit: float = Field(0.0, ge=0.0, description="Deposit amount (0.0 if debit)")
    # Required but nullable: the key is always emitted (stable field order for the
    # grammar), and is null when the statement prints no balance on this row
    # (many US banks; HSBC UK prints it only on the last row of each day).
    # Never computed by the model: a null is honest, an invented balance is not.
    running_balance: Optional[float] = Field(
        ..., description="Post-transaction balance as printed on this row, or null if not printed"
    )
    category: CategoryEnum
    tax_deductible_flag: bool = Field(
        False, description="True if likely business expense, rent, or statutory tax payment"
    )

    @field_validator("date")
    @classmethod
    def real_calendar_date(cls, v: str) -> str:
        # The regex pattern only checks shape; "2024-02-31" matches it.
        # Like one_side_only, this runs after decoding: grammars can't know calendars.
        try:
            _date.fromisoformat(v)
        except ValueError as e:
            raise ValueError(f"not a real calendar date: {v}") from e
        return v

    @model_validator(mode="after")
    def one_side_only(self) -> "TransactionRow":
        # A single bank row moves money in one direction. Both > 0 means the
        # model (or a template) put the same amount in both columns.
        if self.debit > 0 and self.credit > 0:
            raise ValueError("a row cannot have both debit and credit > 0")
        return self


class StatementChunkOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transactions: List[TransactionRow]


def chunk_json_schema() -> dict:
    """JSON Schema handed to XGrammar / Outlines for constrained decoding."""
    return StatementChunkOutput.model_json_schema()
