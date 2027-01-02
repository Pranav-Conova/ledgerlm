"""The outside test set: 5 statements our generator did not make, labelled by hand.

    python -m eval.outside --fetch     download the PDFs (MIT licence, about 200 KB)
    python -m eval.outside             check every label against its PDF
    python -m eval.outside --review    also write review.html: page image next to labels

Test only. Never train on these pages, and never tune a template to match them.

The labels are in outside_labels.csv, one line per transaction. They follow the
rules in gen/sampler.py, plus these, which the generator never needed:
- Lines printed under a transaction with no amount, or 0.00, belong to its narration.
- With two date columns, `date` is the first one (posting date). The second date is
  left out of the narration.
- On a credit card, a purchase is a debit and a refund or reward is a credit.
- A counterparty's account number (IBAN) stays in the narration. It is not a reference.
- When no payment rail is shown, payment_mode is OTHER.
- A row cut by a page break keeps only what its own page shows.

Some fields have more than one fair answer. `accept` lists the others for that row:
"field=answer|answer; field=answer". A scorer must count those as correct.
"""
import argparse
import base64
import csv
import hashlib
import html
import json
import re
import urllib.request
from decimal import Decimal
from pathlib import Path
from typing import Dict, List

import pymupdf

from ledgerlm.audit import audit_rows, by_account, dec
from ledgerlm.extract import page_text
from ledgerlm.schema import StatementChunkOutput, TransactionRow

ROOT = Path(__file__).resolve().parent.parent
LABELS = Path(__file__).with_name("outside_labels.csv")
PDF_DIR = ROOT / "data" / "raw" / "bankstatemently"
URL = "https://huggingface.co/datasets/Bankstatemently/bank-statement-parsing-benchmark/resolve/main/data/"

# Facts copied from the publisher's metadata (sha256, rows) and from the statement
# itself. One account = (rows, opening, closing, total in, total out).
STATEMENTS = {
    "bsb-001": {"country": "SG", "currency": "SGD", "pages": 3,
                "sha256": "d3d5071b90a33272f31bab5c5660d78b2ae29d2c6e1720477f5e8b167f73e843",
                "accounts": [(12, "15450.75", "15271.23", "2002.15", "2181.67")]},
    # Credit card: the balance is money owed, so it is negative here.
    "bsb-002": {"country": "US", "currency": "USD", "pages": 4,
                "sha256": "3700a073ac1262173cbabbd5667cd3a59e04cf0b14e3a865ae25ce21089ab97d",
                "accounts": [(15, "-1847.32", "-9532.91", "13.84", "7699.43")]},
    "bsb-003": {"country": "NL", "currency": "EUR", "pages": 3,
                "sha256": "4945bcda107e6d7845850e728b90c4dba1cb11de5a13356b0794df349e5527c2",
                "accounts": [(22, "15320.00", "14674.96", "5983.38", "6628.42")]},
    # Two accounts (HKD, then USD). No opening balance is printed for either, so these
    # openings are worked out from the first row: they do not check that row.
    "bsb-004": {"country": "HK", "currency": "HKD+USD", "pages": 5,
                "sha256": "67a5b862696fc06e675db53867be6fcc71a4ecc13998193e8b45e2cd63371051",
                "accounts": [(15, "42580.00", "18364.12", "533.79", "24749.67"),
                             (10, "150000.00", "170150.85", "36131.03", "15980.18")]},
    "bsb-005": {"country": "CA", "currency": "CAD", "pages": 2, "year_as": "janv. 25",
                "sha256": "a5cc2a7d210bc657c55b44ac159c5d10b2d71553f3646ce17a64051f918fd960",
                "accounts": [(25, "10750.00", "11133.60", "7269.81", "6886.21")]},
}

MONEY = r"-?\d{1,3}(?:[ .,]\d{3})*[.,]\d{2}(?!\d)"
GAP = rf"(?:\s|{MONEY}|[€$])"          # what may stand between two narration words


class LabelError(AssertionError):
    pass


def fetch() -> None:
    PDF_DIR.mkdir(parents=True, exist_ok=True)
    for sid in STATEMENTS:
        name = f"{sid}-statement.pdf"
        if not (PDF_DIR / name).exists():
            with urllib.request.urlopen(URL + name, timeout=60) as r:
                (PDF_DIR / name).write_bytes(r.read())


def pdf_bytes(sid: str) -> bytes:
    """The PDF, only if it is the exact version that was labelled."""
    path = PDF_DIR / f"{sid}-statement.pdf"
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != STATEMENTS[sid]["sha256"]:
        raise LabelError(f"{path.name} is not the version we labelled (the publisher reissues them)")
    return data


def parse_accept(cell: str) -> Dict[str, List[str]]:
    """
    >>> parse_accept("clean_merchant=|Q8 Fuel; category=Transport")
    {'clean_merchant': ['', 'Q8 Fuel'], 'category': ['Transport']}
    """
    out = {}
    for part in filter(None, (p.strip() for p in cell.split(";"))):
        name, _, values = part.partition("=")
        if name not in TransactionRow.model_fields:
            raise LabelError(f"accept: unknown field {name!r}")
        out[name] = values.split("|")
    return out


def read_labels(path: Path = LABELS) -> List[dict]:
    rows = []
    with open(path, encoding="utf-8-sig", newline="") as f:
        for line, r in enumerate(csv.DictReader(f), 2):
            try:
                row = TransactionRow(
                    account=r["account"] or None, date=r["date"], raw_narration=r["raw_narration"], clean_merchant=r["clean_merchant"],
                    payment_mode=r["payment_mode"], reference_id=r["reference_id"] or None,
                    debit=float(r["debit"] or 0), credit=float(r["credit"] or 0),
                    running_balance=float(r["running_balance"]) if r["running_balance"] else None,
                    category=r["category"], tax_deductible_flag=r["category"] == "Tax_Government")
                accept = parse_accept(r["accept"])
                for name, values in accept.items():       # alternatives must be legal answers too
                    for v in values:
                        TransactionRow(**{**row.model_dump(), name: v})
            except ValueError as e:
                raise LabelError(f"{path.name} line {line}: {e}") from e
            rows.append({"statement": r["statement"], "page": int(r["page"]), "row": row, "accept": accept})
    return rows


def _money(s: str) -> Decimal:
    digits = re.sub(r"\D", "", s)
    return Decimal(("-" if s.startswith("-") else "") + digits[:-2] + "." + digits[-2:])


def check_page(text: str, rows: List[TransactionRow], where: str = "") -> None:
    """Find each row on the page, in order, and compare the figures printed beside it.

    Only amounts may stand between two words of a narration, so a missing or
    misspelt word fails, and so does an amount taken from a neighbouring row.
    """
    flat, pos = " ".join(text.split()), 0
    for r in rows:
        words = [re.escape(w) for w in r.raw_narration.split()]
        m = re.compile(f"({GAP}+)".join(words) + f"({GAP}*)").search(flat, pos)
        if not m:
            raise LabelError(f"{where}: narration not found on the page: {r.raw_narration!r}")
        printed = [_money(x) for g in m.groups() for x in re.findall(MONEY, g)]
        printed = [x for x in printed if x]              # 0.00 on continuation lines
        want = [dec(r.debit or r.credit)] + ([dec(r.running_balance)] if r.running_balance is not None else [])
        if [abs(x) for x in printed] != [abs(x) for x in want]:
            raise LabelError(f"{where}: {r.raw_narration!r} prints {printed}, label has {want}")
        day = int(r.date[-2:])
        before = flat[pos:m.start()].split()[-12:]       # the date stands just before the narration
        if not any(re.match(rf"0?{day}(\D|$)", w) or re.search(rf"/{day:02d}$", w) for w in before):
            raise LabelError(f"{where}: day {day} not printed before {r.raw_narration!r}")
        pos = m.end()


def load() -> List[dict]:
    """Every page of the test set in the pairs.jsonl format, after all checks."""
    labels, pairs = read_labels(), []
    unknown = {x["statement"] for x in labels} - set(STATEMENTS)
    if unknown:
        raise LabelError(f"unknown statements {unknown}")
    for sid, info in STATEMENTS.items():
        mine = [x for x in labels if x["statement"] == sid]
        rows = [x["row"] for x in mine]
        if len(rows) != sum(a[0] for a in info["accounts"]):
            raise LabelError(f"{sid}: {len(rows)} rows labelled")
        if [x["page"] for x in mine] != sorted(x["page"] for x in mine):
            raise LabelError(f"{sid}: rows are not in page order")
        owner = [i for i, a in enumerate(info["accounts"]) for _ in range(a[0])]
        start, before = 0, []        # before[i] = balance just before row i
        for n, opening, closing, total_in, total_out in info["accounts"]:
            part = rows[start:start + n]
            res = audit_rows(part, opening, closing)
            if not res.verified:
                raise LabelError(f"{sid}: does not reconcile: {res}")
            if sum(dec(r.credit) for r in part) != Decimal(total_in) or \
               sum(dec(r.debit) for r in part) != Decimal(total_out):
                raise LabelError(f"{sid}: totals differ from the ones the statement prints")
            before += [audit_rows(part[:i], opening).last_balance for i in range(n)]
            start += n
        with pymupdf.open("pdf", pdf_bytes(sid)) as doc:
            texts = [page_text(p) for p in doc]
        if len(texts) != info["pages"] or any(x["page"] not in range(1, len(texts) + 1) for x in mine):
            raise LabelError(f"{sid}: page numbers do not fit the PDF")
        for n, text in enumerate(texts, 1):
            here = [x for x in mine if x["page"] == n]
            on_page = [x["row"] for x in here]
            owners = {i for i, x in zip(owner, mine) if x["page"] == n}
            if len(by_account(on_page)) != max(len(owners), bool(on_page)) or \
               any((r.account is not None) != (len(owners) > 1) or (r.account or "") not in text for r in on_page):
                raise LabelError(f"{sid} p{n}: account must be given, as printed, only where a page lists two")
            check_page(text, on_page, f"{sid} p{n}")
            openings = {}                                       # as in pairs.jsonl; "" = the only account
            for r, x, bal in zip(rows, mine, before):
                if x["page"] == n:
                    openings.setdefault(r.account or "", str(bal))
            pairs.append({
                "id": f"{sid}-p{n}", "template": sid, "region": info["country"],
                "kind": "transactions" if here else "no_transactions",
                "page": n, "pages": len(texts), "newest_first": False, "scan": None,
                "openings": openings,
                # False: the page prints no year, so the date needs help from another page
                "year_on_page": all(info.get("year_as", r.date[:4]) in text for r in on_page),
                "input": text,
                "target": json.loads(StatementChunkOutput(transactions=on_page).model_dump_json()),
                "accept": [x["accept"] for x in here],
            })
    return pairs


def write_review(pairs: List[dict], out: Path) -> None:
    """A local page for checking the labels by eye."""
    e = html.escape
    cols = ["account", "date", "raw_narration", "clean_merchant", "payment_mode", "reference_id",
            "debit", "credit", "running_balance", "category"]
    h = ["<!DOCTYPE html><meta charset='utf-8'><title>Review the outside test set</title><style>"
         "body{font:14px system-ui;margin:24px;background:#fff;color:#111}"
         "section{display:grid;grid-template-columns:minmax(0,2fr) minmax(0,3fr);gap:20px;margin-bottom:40px}"
         "img{width:100%;border:1px solid #bbb;position:sticky;top:8px}.t{overflow-x:auto}"
         "table{border-collapse:collapse;font-size:12px}td,th{border:1px solid #ccc;padding:4px 6px;"
         "text-align:left;vertical-align:top}.alt{background:#fff3cd}small{color:#555;display:block}</style>"
         "<h1>Review the outside test set</h1><p>Compare each page with its labels. Yellow cells have more than "
         "one fair answer; the others we accept are in small print. To change a label, edit "
         "<code>eval/outside_labels.csv</code> and run <code>python -m eval.outside --review</code> again.</p>"]
    for sid in STATEMENTS:
        with pymupdf.open("pdf", pdf_bytes(sid)) as doc:
            for p in (p for p in pairs if p["template"] == sid):
                rows = p["target"]["transactions"]
                h.append(f"<h2>{e(p['id'])}: {len(rows)} transactions</h2>")
                if not rows:
                    h.append("<p>Labelled as a page with no transactions.</p>")
                png = base64.b64encode(doc[p["page"] - 1].get_pixmap(dpi=110).tobytes("png")).decode()
                h.append(f"<section><div><img alt='{e(p['id'])}' src='data:image/png;base64,{png}'></div><div class='t'>")
                if rows:
                    h.append("<table><tr>" + "".join(f"<th>{c}</th>" for c in cols) + "</tr>")
                for r, alt in zip(rows, p["accept"]):
                    h.append("<tr>")
                    for c in cols:
                        v = r[c]
                        if c in ("debit", "credit", "running_balance"):
                            v = f"{v:,.2f}" if v else ""
                        also = ", ".join(x or "(empty)" for x in alt.get(c, []))
                        h.append(f"<td{' class=alt' if also else ''}>{e(str(v or ''))}"
                                 + (f"<small>or {e(also)}</small>" if also else "") + "</td>")
                    h.append("</tr>")
                h.append(("</table>" if rows else "") + "</div></section>")
    out.write_text("\n".join(h), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--fetch", action="store_true")
    ap.add_argument("--review", action="store_true")
    args = ap.parse_args()
    if args.fetch:
        fetch()
    pairs = load()
    rows = sum(len(p["target"]["transactions"]) for p in pairs)
    empty = sum(p["kind"] == "no_transactions" for p in pairs)
    alts = sum(bool(a) for p in pairs for a in p["accept"])
    print(f"{len(STATEMENTS)} statements, {len(pairs)} pages ({empty} with no transactions), {rows} rows: all checks passed")
    print(f"{alts} rows have a field with more than one accepted answer")
    print("pages with no year:", [p["id"] for p in pairs if not p["year_on_page"]])
    if args.review:
        out = PDF_DIR / "review.html"
        write_review(pairs, out)
        print("wrote", out)


if __name__ == "__main__":
    main()
