"""Build (page text -> JSON target) training pairs.

    python -m gen.build --n 50 --seed 0 --out data/synthetic/v0

Writes
  pairs.jsonl       one line per page: input text, target JSON, opening balance
  statements.jsonl  one line per statement: header facts and all rows (for multi-page eval)
  pdf/*.pdf         only with --keep-pdf (useful for eyeballing; large)

Every pair passes three gates or the build fails loudly:
  1. schema    target validates as StatementChunkOutput
  2. audit     page rows reconcile from the page's opening to its closing balance
  3. visible   every amount and non-null balance string appears in the page text,
               so the text and target really describe the same rows
"""
import argparse
import json
import random
from decimal import Decimal
from pathlib import Path

from ledgerlm.audit import audit_rows
from ledgerlm.extract import pdf_pages_text
from ledgerlm.schema import StatementChunkOutput

from .sampler import sample_statement
from .templates import TEMPLATES, fmt


class GateError(AssertionError):
    pass


def build_statement(template: str, seed: int):
    region, render, printed = TEMPLATES[template]
    rng = random.Random(seed)
    st = sample_statement(region, rng)
    pdf, ranges = render(st, rng)
    texts = pdf_pages_text(pdf)
    if len(texts) != len(ranges):
        raise GateError(f"{template}/{seed}: {len(texts)} pages extracted, {len(ranges)} expected")

    # Targets hold only what the page prints: null out balances the template hides.
    shown = printed(st.rows) if printed else [True] * len(st.rows)
    labels = [r if s else r.model_copy(update={"running_balance": None}) for r, s in zip(st.rows, shown)]

    pairs = []
    for p, ((a, b), text) in enumerate(zip(ranges, texts)):
        rows = labels[a:b]
        opening = st.opening if a == 0 else Decimal(str(st.rows[a - 1].running_balance))
        target = StatementChunkOutput(transactions=rows)                       # gate 1
        res = audit_rows(rows, opening, st.rows[b - 1].running_balance)
        if not res.reconciled:                                                  # gate 2
            raise GateError(f"{template}/{seed} p{p}: audit failed {res.mismatches[:2]} closing_ok={res.closing_ok}")
        for r in rows:                                                          # gate 3
            if fmt(r.debit or r.credit) not in text:
                raise GateError(f"{template}/{seed} p{p}: amount {r.debit or r.credit} not in text")
            if r.running_balance is not None and fmt(abs(Decimal(str(r.running_balance)))) not in text:
                raise GateError(f"{template}/{seed} p{p}: balance {r.running_balance} not in text")
        pairs.append({
            "id": f"{template}-{seed:06d}-p{p + 1}",
            "template": template, "region": region, "seed": seed,
            "page": p + 1, "pages": len(ranges),
            "opening_balance": str(opening),
            "input": text,
            "target": json.loads(target.model_dump_json()),
        })
    stmt = {
        "id": f"{template}-{seed:06d}", "template": template, "region": region,
        "currency": st.currency, "period": [st.period_start.isoformat(), st.period_end.isoformat()],
        "opening_balance": str(st.opening), "closing_balance": str(st.closing),
        "pages": len(ranges), "meta": st.meta,
        "rows": [json.loads(r.model_dump_json()) for r in labels],
    }
    return pdf, pairs, stmt


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=20, help="statements per template")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", default="data/synthetic/v0")
    ap.add_argument("--templates", nargs="*", default=list(TEMPLATES))
    ap.add_argument("--keep-pdf", action="store_true")
    a = ap.parse_args(argv)

    out = Path(a.out)
    (out / "pdf").mkdir(parents=True, exist_ok=True) if a.keep_pdf else out.mkdir(parents=True, exist_ok=True)
    n_pairs = n_rows = 0
    with open(out / "pairs.jsonl", "w", encoding="utf-8") as fp, \
         open(out / "statements.jsonl", "w", encoding="utf-8") as fs:
        for t in a.templates:
            for i in range(a.n):
                seed = a.seed + i
                pdf, pairs, stmt = build_statement(t, seed)
                if a.keep_pdf:
                    (out / "pdf" / f"{stmt['id']}.pdf").write_bytes(pdf)
                for p in pairs:
                    fp.write(json.dumps(p, ensure_ascii=False) + "\n")
                fs.write(json.dumps(stmt, ensure_ascii=False) + "\n")
                n_pairs += len(pairs)
                n_rows += len(stmt["rows"])
    print(f"{len(a.templates) * a.n} statements, {n_pairs} pages/pairs, {n_rows} rows -> {out}")


if __name__ == "__main__":
    main()
