"""Build (page text -> JSON target) training pairs.

    python -m gen.build --n 50 --seed 0 --out data/synthetic/v0

Writes
  pairs.jsonl       one line per page: input text, target JSON, opening balance
  statements.jsonl  one line per statement: header facts and all rows (for multi-page eval)
  pdf/*.pdf         only with --keep-pdf (useful for eyeballing; large)

Every pair passes three gates or the build fails loudly:
  1. schema    target validates as StatementChunkOutput
  2. audit     rows reconcile page by page, and the last page lands on the closing balance
  3. visible   every amount and non-null balance string appears in the page text,
               so the text and target really describe the same rows

With --scan-share, that share of pages is replaced by the OCR text of a synthetic
scan (gen/scan.py). A scan that lost an amount or date is not used and the clean
page stays. `scan` holds the damage level, or null for a clean page. A misread ID
is copied into that pair's target; statements.jsonl keeps the true one.
"""
import argparse
import json
import os
import random
from concurrent.futures import ProcessPoolExecutor
from decimal import Decimal
from pathlib import Path

import pymupdf

from ledgerlm.audit import audit_rows
from ledgerlm.extract import pdf_pages_text
from ledgerlm.schema import StatementChunkOutput

from .info_pages import render_info
from .sampler import sample_statement
from .scan import scanned_text
from .templates import HELD_OUT, TEMPLATES, fmt


class GateError(AssertionError):
    pass


def _add_scans(pdf: bytes, pairs: list, share: float) -> None:
    """Swap a share of the pages for their scanned version, in place."""
    for p in pairs:
        # own random stream: turning scans on does not change the statements
        rng = random.Random(f"scan/{p['id']}")
        p["scan"] = None
        if rng.random() >= share:
            continue
        rows = StatementChunkOutput(**p["target"]).transactions
        with pymupdf.open("pdf", pdf) as doc:
            got = scanned_text(doc[p["page"] - 1], p["input"], rows, rng)
        if got:
            p["input"], shown, p["scan"] = got
            p["target"] = json.loads(StatementChunkOutput(transactions=shown).model_dump_json())
        else:
            p["scan_failed"] = True


def build_statement(template: str, seed: int, scan_share: float = 0.0):
    region, render, labels, newest_first = {**TEMPLATES, **HELD_OUT}[template]
    rng = random.Random(seed)
    st = sample_statement(region, rng)
    pdf, ranges = render(st, rng)
    texts = pdf_pages_text(pdf)
    if len(texts) != len(ranges):
        raise GateError(f"{template}/{seed}: {len(texts)} pages extracted, {len(ranges)} expected")

    # Targets hold only what the page prints, in the order it prints it.
    targets = labels(st) if labels else st.rows

    pairs = []
    carry = st.opening      # computed through rows that print no balance
    pages = list(enumerate(zip(ranges, texts)))
    # The balance chain runs oldest to newest, so walk newest-first statements backwards.
    for p, ((a, b), text) in reversed(pages) if newest_first else pages:
        rows = targets[a:b]
        by_date = rows[::-1] if newest_first else rows
        is_last = a == 0 if newest_first else b == len(targets)
        opening = carry
        target = StatementChunkOutput(transactions=rows)                       # gate 1
        res = audit_rows(by_date, opening, st.closing if is_last else None)
        if not res.reconciled:                                                  # gate 2
            raise GateError(f"{template}/{seed} p{p}: audit failed {res.mismatches[:2]} closing_ok={res.closing_ok}")
        carry = res.last_balance
        for r in rows:                                                          # gate 3
            if fmt(r.debit or r.credit) not in text:
                raise GateError(f"{template}/{seed} p{p}: amount {r.debit or r.credit} not in text")
            if r.running_balance is not None and fmt(abs(Decimal(str(r.running_balance)))) not in text:
                raise GateError(f"{template}/{seed} p{p}: balance {r.running_balance} not in text")
        pairs.append({
            "id": f"{template}-{seed:06d}-p{p + 1}",
            "template": template, "region": region, "seed": seed, "kind": "transactions",
            "page": p + 1, "pages": len(ranges),
            "newest_first": newest_first,
            "opening_balance": str(opening),    # before the page's oldest row
            "input": text,
            "target": json.loads(target.model_dump_json()),
        })
    pairs.sort(key=lambda x: x["page"])
    _add_scans(pdf, pairs, scan_share)
    stmt = {
        "id": f"{template}-{seed:06d}", "template": template, "region": region,
        "currency": st.currency, "period": [st.period_start.isoformat(), st.period_end.isoformat()],
        "opening_balance": str(st.opening), "closing_balance": str(st.closing),
        "pages": len(ranges), "newest_first": newest_first, "meta": st.meta,
        "rows": [json.loads(r.model_dump_json()) for r in targets],
    }
    return pdf, pairs, stmt


def build_info(template: str, seed: int, scan_share: float = 0.0):
    """One page with no transactions; the target is an empty list."""
    region, _, _, newest_first = {**TEMPLATES, **HELD_OUT}[template]
    rng = random.Random(seed)
    st = sample_statement(region, rng)
    pdf, kind = render_info(template, st, rng)
    texts = pdf_pages_text(pdf)
    if len(texts) != 1 or st.account_no not in texts[0]:
        raise GateError(f"{template}/{seed}: bad {kind} page")
    pair = {
        "id": f"{template}-{seed:06d}-{kind}",
        "template": template, "region": region, "seed": seed, "kind": kind,
        "page": 1, "pages": 1, "newest_first": newest_first,
        "opening_balance": str(st.opening),
        "input": texts[0],
        "target": json.loads(StatementChunkOutput(transactions=[]).model_dump_json()),
    }
    _add_scans(pdf, [pair], scan_share)
    return pdf, [pair], None


def _build(job):
    fn, *args = job
    return fn(*args)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=20, help="statements per template")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", default="data/synthetic/v0")
    ap.add_argument("--templates", nargs="*", default=list(TEMPLATES),
                    choices=[*TEMPLATES, *HELD_OUT], help="default: all training templates, never the held-out one")
    ap.add_argument("--keep-pdf", action="store_true")
    ap.add_argument("--info-every", type=int, default=4,
                    help="add one page with no transactions per this many statements (0 = none)")
    ap.add_argument("--scan-share", type=float, default=0.0,
                    help="share of pages to turn into OCR text, e.g. 0.1 (needs Tesseract; ~4 s of CPU a page)")
    ap.add_argument("--workers", type=int, default=min(4, os.cpu_count() or 1))
    a = ap.parse_args(argv)

    out = Path(a.out)
    (out / "pdf").mkdir(parents=True, exist_ok=True) if a.keep_pdf else out.mkdir(parents=True, exist_ok=True)
    n_pairs = n_rows = n_info = n_scan = n_failed = 0
    jobs = []
    for t in a.templates:
        jobs += [(build_statement, t, a.seed + i, a.scan_share) for i in range(a.n)]
        if a.info_every:
            jobs += [(build_info, t, a.seed + i, a.scan_share) for i in range(0, a.n, a.info_every)]
    workers = a.workers if len(jobs) >= 100 else 1      # starting processes costs more than a small build
    pool = ProcessPoolExecutor(workers) if workers > 1 else None
    # both kinds of map keep job order, so the files do not depend on the worker count
    built = pool.map(_build, jobs, chunksize=10) if pool else map(_build, jobs)
    with open(out / "pairs.jsonl", "w", encoding="utf-8") as fp, \
         open(out / "statements.jsonl", "w", encoding="utf-8") as fs:
        for pdf, pairs, stmt in built:
            if a.keep_pdf:
                (out / "pdf" / f"{stmt['id'] if stmt else pairs[0]['id']}.pdf").write_bytes(pdf)
            for p in pairs:
                n_scan += p["scan"] is not None
                n_failed += p.pop("scan_failed", False)
                fp.write(json.dumps(p, ensure_ascii=False) + "\n")
            if stmt:
                fs.write(json.dumps(stmt, ensure_ascii=False) + "\n")
                n_rows += len(stmt["rows"])
            else:
                n_info += 1
            n_pairs += len(pairs)
    if pool:
        pool.shutdown()
    print(f"{len(a.templates) * a.n} statements, {n_pairs} pages/pairs ({n_info} without transactions), {n_rows} rows, {n_scan} scanned ({n_failed} scans rejected) -> {out}")


if __name__ == "__main__":
    main()
