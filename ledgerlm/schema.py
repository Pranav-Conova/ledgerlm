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

CategoryEnum = Literal[
    "Salary_Income",
    "Client_Revenue",
    "Rent_Housing",
    "Food_Dining",
    "Shopping_Retail",
    "Healthcare_Medical",
    "Utilities_Bills",
    "Travel_Transit",
    "UPI_P2P_Transfer",
    "Software_Subscriptions",
    "EMI_Loan_Repayment",
    "Tax_Government",
    "ATM_Cash",
    "Other",
]

PaymentModeEnum = Literal[
    "UPI", "NEFT", "RTGS", "IMPS", "ACH", "WIRE", "CARD", "CHEQUE", "CASH", "OTHER"
]

ISO_DATE = r"^\d{4}-\d{2}-\d{2}$"


class TransactionRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: str = Field(..., pattern=ISO_DATE, description="Normalized ISO-8601 date YYYY-MM-DD")
    raw_narration: str = Field(..., min_length=1, description="Stitched single-line original narration")
    clean_merchant: str = Field(..., description="Normalized counterparty or merchant name")
    payment_mode: PaymentModeEnum
    reference_id: Optional[str] = Field(None, description="Extracted UTR, UPI ref, or cheque number")
    debit: float = Field(0.0, ge=0.0, description="Withdrawal amount (0.0 if credit)")
    credit: float = Field(0.0, ge=0.0, description="Deposit amount (0.0 if debit)")
    running_balance: float = Field(..., description="Post-transaction account balance")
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
