"""Phase 0: audit AgamiAI ground-truth JSON for running-balance consistency.

Handles both layouts:
  Type1: debit / credit / balance
  Type2: cr_dr ("CR"/"DR") + transaction_amount / available_balance

Usage:
  .venv/Scripts/python -I scripts/audit_agami.py data/raw/agami_audit
"""
import json
import sys
from decimal import Decimal
from pathlib import Path

TOL = Decimal("0.01")


def dec(x) -> Decimal:
    return Decimal(str(x)) if x not in (None, "", "-") else Decimal("0")


def signed_delta(t: dict) -> Decimal:
    if "transaction_amount" in t:  # Type2
        amt = dec(t["transaction_amount"])
        return amt if t["cr_dr"].upper() == "CR" else -amt
    return dec(t.get("credit")) - dec(t.get("debit"))  # Type1


def balance_of(t: dict) -> Decimal:
    return dec(t["available_balance"] if "available_balance" in t else t["balance"])


def audit(path: Path) -> tuple[int, int, bool]:
    d = json.loads(path.read_text(encoding="utf-8"))
    prev = dec(d["opening_balance"])
    bad = 0
    for t in d["transactions"]:
        if abs(prev + signed_delta(t) - balance_of(t)) > TOL:
            bad += 1
        prev = balance_of(t)
    closes = abs(prev - dec(d["closing_balance"])) <= TOL
    return len(d["transactions"]), bad, closes


def main(folder: str) -> None:
    total_rows = total_bad = clean_docs = docs = 0
    for p in sorted(Path(folder).glob("*.json")):
        n, bad, closes = audit(p)
        docs += 1
        total_rows += n
        total_bad += bad
        clean_docs += bad == 0
        print(f"{p.name:22s} rows={n:4d} mismatches={bad:3d} closing_ok={closes}")
    print(f"\nDOCS={docs} clean_docs={clean_docs} rows={total_rows} "
          f"bad_rows={total_bad} ({100 * total_bad / max(total_rows, 1):.1f}%)")


if __name__ == "__main__":
    main(sys.argv[1])
