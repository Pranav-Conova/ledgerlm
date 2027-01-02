"""The prompts. Training, evaluation and production must all build messages here,
so the model always sees the same words.

Two styles:
  "short"  for our fine-tuned model. It learned the rules from examples, so the
           prompt only names the task.
  "rules"  for models we did not train. It spells out every labelling rule from
           gen/sampler.py and can add worked examples. Without it an untrained model
           would lose points for rules nobody told it.
"""
import json
from typing import List, Sequence, get_args

from .schema import CategoryEnum, PaymentModeEnum

SYSTEM = (
    "Extract every transaction from this bank statement page as JSON. "
    "Return one object with a \"transactions\" list. Each transaction has: account, date (YYYY-MM-DD), "
    "raw_narration, clean_merchant, payment_mode, reference_id, debit, credit, running_balance, "
    "category, tax_deductible_flag. Keep the printed order. Use null for a reference_id or "
    "running_balance that is not printed. Give the account number only if the page lists transactions of "
    "more than one account, otherwise null. Do not include totals or brought/carried forward lines."
)

RULES = SYSTEM + f"""

Answer with the JSON object only: no explanation and no code fence. If the page lists no transactions, answer {{"transactions":[]}}. Never invent a value the page does not show.

Fields, in this order:
- account: the number as printed in the heading above the row, only if this page lists transactions of two or more accounts. Otherwise null.
- date: the transaction's date. Take the year from the statement period. If the date is left blank because it repeats, use the date above. If there are two dates, use the first.
- raw_narration: all description text printed between the date and the amount, including any payment type code. Join wrapped lines with single spaces. Leave out a second date column.
- clean_merchant: the other party in normal capitalisation, without store numbers, places or codes ("SQ *STARBUCKS STORE #467 DENVER CO" is "Starbucks"). For a person, only as much of the name as is printed. Use "" if no other party is named, as for checks, cash machines, transfers between own accounts, bank fees and interest.
- payment_mode: the payment method the line shows, one of: {", ".join(get_args(PaymentModeEnum))}. A PayPal payment taken from a bank account is ACH. UK codes: DD is DIRECT_DEBIT, SO is STANDING_ORDER, FPI and FPO are FASTER_PAYMENT, BGC is BACS, CHP is CHAPS, TFR is INTERNAL_TRANSFER, CHQ is CHECK. Cash machine withdrawals are CASH. Bank fees and interest, and lines that show no method, are OTHER.
- reference_id: the ID printed for the payment, such as a check number, PPD or WEB ID, trace number, direct debit reference or transfer number. If a wire prints several, use the TRN. Always null for card payments.
- debit: money out as a positive number, otherwise 0.0.
- credit: money in as a positive number, otherwise 0.0.
- running_balance: the balance printed on that row, negative if overdrawn (OD). If the row prints none, null. Never calculate it.
- category: one of: {", ".join(get_args(CategoryEnum))}. Payments to or from a person, and between own accounts, are Transfer. Money from a company is Other_Income, unless it is wages. Credit card bill payments are Loan_Repayment. Council tax and TV licence are Tax_Government. Checks, and wires or CHAPS payments to a company, are Other.
- tax_deductible_flag: true for Tax_Government and for business software and cloud services, otherwise false."""


def answer_text(target: dict) -> str:
    """The answer exactly as the model should write it: no spaces, to save tokens."""
    return json.dumps(target, ensure_ascii=False, separators=(",", ":"))


def build_messages(page: str, style: str = "short", shots: Sequence[dict] = ()) -> List[dict]:
    """Chat messages for one page. `shots` are worked examples with `input` and `target`."""
    out = [{"role": "system", "content": {"short": SYSTEM, "rules": RULES}[style]}]
    for s in shots:
        out += [{"role": "user", "content": s["input"]},
                {"role": "assistant", "content": answer_text(s["target"])}]
    return out + [{"role": "user", "content": page}]
