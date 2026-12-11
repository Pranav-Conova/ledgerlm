"""Phase 0: inspect one AgamiAI sample statement.

Shows three things:
  1. What the ground-truth JSON looks like.
  2. What PyMuPDF text extraction produces from the PDF (the "dirty" model input).
  3. Whether the running balance in the JSON reconciles (prev - debit + credit == balance).

Usage:
  .venv/Scripts/python -I scripts/inspect_sample.py data/raw/agami_sample/type1_00001
"""
import json
import sys
from decimal import Decimal
from pathlib import Path

import pymupdf


def to_dec(x) -> Decimal:
    # Decimal(str(float)) avoids binary float artifacts like 0.1 + 0.2 = 0.30000000000000004
    return Decimal(str(x)) if x is not None else Decimal("0")


def main(stem: str) -> None:
    stem_path = Path(stem)
    data = json.loads(stem_path.with_suffix(".json").read_text(encoding="utf-8"))
    txns = data["transactions"]

    print("=== 1. GROUND TRUTH JSON ===")
    print("top-level keys:", list(data.keys()))
    print("opening_balance:", data["opening_balance"], "| closing_balance:", data["closing_balance"])
    print("transaction count:", len(txns))
    print("first 3 transactions:")
    for t in txns[:3]:
        print("  ", json.dumps(t, ensure_ascii=False))

    print("\n=== 2. PYMUPDF EXTRACTED TEXT (first page, first 60 lines) ===")
    doc = pymupdf.open(stem_path.with_suffix(".pdf"))
    print("pages:", doc.page_count)
    lines = doc[0].get_text("text").splitlines()
    for i, line in enumerate(lines[:60]):
        print(f"{i:02d}| {line}")

    print("\n=== 3. BALANCE AUDIT ===")
    prev = to_dec(data["opening_balance"])
    bad = 0
    skipped_failed = 0
    for i, t in enumerate(txns):
        expected = prev - to_dec(t["debit"]) + to_dec(t["credit"])
        actual = to_dec(t["balance"])
        if abs(expected - actual) > Decimal("0.01"):
            bad += 1
            if bad <= 5:
                print(f"  row {i}: expected {expected} got {actual} failed={t.get('failed')} desc={t['description'][:50]}")
        if t.get("failed"):
            skipped_failed += 1
        prev = actual
    print(f"rows: {len(txns)} | mismatches: {bad} | rows marked failed: {skipped_failed}")
    print("final balance:", prev, "| closing_balance in header:", data["closing_balance"])


if __name__ == "__main__":
    main(sys.argv[1])
