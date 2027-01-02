"""Score a model's answers against the labels.

    python -m eval.score outside runs/some-model/outside.jsonl

The answers file has one line per page: {"id": page id, "output": the model's raw text}.
A page with no answer counts as wrong, so a model can't gain by skipping hard pages.

How a page is scored
  1. Read the JSON. Text around it or a code fence is forgiven here, but then the page
     does not count as `valid`.
  2. Line up the model's rows with the label rows, in printed order. Two rows may pair
     only if they share the amount or most of the narration.
  3. Compare field by field. F1 counts missing rows and invented rows as errors.

What counts as equal
  amounts         to the cent; a missing one is 0.00 (balance: "not printed")
  clean_merchant  ignoring case, spaces and punctuation
  raw_narration, reference_id, account   ignoring case and spaces
  everything else exactly. On a page that prints no year, only month and day count.
  A label's `accept` list names other fair answers.

`money` = date, debit, credit and balance all right. `all` = every field right except
tax_deductible_flag, which the outside labels only derive from the category.
"""
import argparse
import json
import random
import re
from collections import defaultdict
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple

from ledgerlm.audit import audit_rows, dec
from ledgerlm.parsing import parse_amount
from ledgerlm.schema import StatementChunkOutput, TransactionRow

from .sets import FINAL, SETS, load_set, read_jsonl

FIELDS = list(TransactionRow.model_fields)
AMOUNTS = ("debit", "credit", "running_balance")
MONEY = ("date", *AMOUNTS)
ALL = tuple(f for f in FIELDS if f != "tax_deductible_flag")
UNREADABLE = "unreadable"


def _no_constant(name):
    raise ValueError(f"{name} is not JSON")


def read_output(text: str) -> Tuple[List[dict], bool, bool]:
    """(rows, parsed, valid). valid = the raw text is exactly what the schema asks for."""
    text = (text or "").strip()
    try:
        # strict: the amount "4.50" as a string is not valid, even if we can read it
        StatementChunkOutput.model_validate_json(text, strict=True)
        valid = True
    except ValueError:
        valid = False
    starts = [i for i in (text.find("{"), text.find("[")) if i >= 0]
    end = max(text.rfind("}"), text.rfind("]"))
    try:
        data = json.loads(text[min(starts):end + 1], parse_constant=_no_constant)
    except (ValueError, RecursionError):
        return [], False, False
    rows = data.get("transactions") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        return [], False, False
    return [r if isinstance(r, dict) else {} for r in rows], True, valid


def norm(field: str, v: Any, year: bool = True) -> Any:
    """The form in which two answers are compared."""
    if field in AMOUNTS:
        if v is None or v == "":
            return None if field == "running_balance" else Decimal(0)
        try:
            if isinstance(v, bool):
                raise ValueError
            return (dec(v) if isinstance(v, (int, float)) else parse_amount(v) or Decimal(0)).quantize(Decimal("0.01"))
        except (ValueError, ArithmeticError, AttributeError):
            return UNREADABLE
    if field == "tax_deductible_flag":
        return False if v is None else v
    s = "" if v is None else str(v)
    if field == "clean_merchant":
        return re.sub(r"[\W_]", "", s.casefold())
    if field in ("raw_narration", "reference_id", "account"):
        return re.sub(r"\s", "", s.casefold())
    if field == "date" and not year:
        return s[-5:]
    return s


def _amount(r: dict) -> Any:
    return r["debit"] or r["credit"]


def _similarity(a: dict, b: dict) -> float:
    """0 = these two rows may not be paired."""
    same_amount = UNREADABLE not in (_amount(a), _amount(b)) and _amount(a) == _amount(b)
    overlap = 2 * len(a["words"] & b["words"]) / ((len(a["words"]) + len(b["words"])) or 1)
    if not same_amount and overlap < 0.6:
        return 0.0
    return (2 * same_amount + 2 * overlap + (a["date"] == b["date"])
            + (a["running_balance"] == b["running_balance"]))


def align(gold: List[dict], pred: List[dict]) -> List[Tuple[int, int]]:
    """Best order-keeping pairing of normalised rows, as (gold index, pred index)."""
    n, m = len(gold), len(pred)
    sim = [[_similarity(g, p) for p in pred] for g in gold]
    best = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            best[i][j] = max(best[i + 1][j], best[i][j + 1],
                             sim[i][j] + best[i + 1][j + 1] if sim[i][j] else 0.0)
    out, i, j = [], 0, 0
    while i < n and j < m:
        if sim[i][j] and best[i][j] == sim[i][j] + best[i + 1][j + 1]:
            out.append((i, j))
            i, j = i + 1, j + 1
        elif best[i][j] == best[i + 1][j]:
            i += 1
        else:
            j += 1
    return out


def _normalised(rows: List[dict], year: bool) -> List[dict]:
    out = []
    for r in rows:
        n = {f: norm(f, r.get(f), year) for f in FIELDS}
        n["words"] = set(str(r.get("raw_narration") or "").casefold().split())
        out.append(n)
    return out


def reconciles(page: dict, gold: List[dict], pred: List[dict]) -> Optional[bool]:
    """Would the balance audit accept this answer? It knows each account's balance
    before the page and after it. None if the page has no transactions."""
    if not gold:
        return None
    if any(UNREADABLE in [r[f] for f in AMOUNTS] for r in pred):
        return False
    groups = lambda rows, key: {k: [SimpleNamespace(**{f: r[f] for f in AMOUNTS}) for r in rows if key(r) == k]
                                for k in {key(r) for r in rows}}
    openings = {norm("account", k): v for k, v in page["openings"].items()}
    if len(openings) == 1:
        only = next(iter(openings))
        g, p = groups(gold, lambda r: only), groups(pred, lambda r: only)
    else:
        g, p = groups(gold, lambda r: r["account"]), groups(pred, lambda r: r["account"])
    if set(g) != set(p):
        return False
    step = -1 if page["newest_first"] else 1
    return all(audit_rows(p[k][::step], openings[k], audit_rows(g[k][::step], openings[k]).last_balance).reconciled
               for k in g)


def score_page(page: dict, output: str) -> dict:
    raw, parsed, valid = read_output(output)
    year = page.get("year_on_page", True)
    labels = page["target"]["transactions"]
    gold, pred = _normalised(labels, year), _normalised(raw, year)
    accept = page.get("accept") or [{}] * len(gold)
    rows = [{"right": set(), "label": g} for g in labels]        # one per label row
    for i, j in align(gold, pred):
        for f in FIELDS:
            fair = [gold[i][f], *(norm(f, v, year) for v in accept[i].get(f, []))]
            if pred[j][f] in fair:
                rows[i]["right"].add(f)
        rows[i]["found"] = True
    money = len(gold) == len(pred) and all(r["right"] >= set(MONEY) for r in rows)
    return {"page": page, "parsed": parsed, "valid": valid, "n_pred": len(pred), "rows": rows,
            "money_page": parsed and money, "reconciles": reconciles(page, gold, pred) if parsed else (None if not gold else False)}


def summarise(pages: List[dict]) -> Dict[str, Optional[float]]:
    rows = [r for p in pages for r in p["rows"]]
    total = len(rows) + sum(p["n_pred"] for p in pages)
    f1 = lambda test: 2 * sum(map(test, rows)) / total if total else None
    share = lambda xs: sum(xs) / len(xs) if xs else None
    full = [p for p in pages if p["rows"]]
    passed = [p for p in full if p["reconciles"]]
    return {
        "pages": len(pages), "rows": len(rows),
        "parsed": share([p["parsed"] for p in pages]),
        "valid": share([p["valid"] for p in pages]),
        "row_found": f1(lambda r: r.get("found", False)),
        **{f: f1(lambda r, f=f: f in r["right"]) for f in FIELDS},
        "money": f1(lambda r: r["right"] >= set(MONEY)),
        "all": f1(lambda r: r["right"] >= set(ALL)),
        "page_money": share([p["money_page"] for p in full]),
        "page_reconciles": share([p["reconciles"] for p in full]),
        # the dangerous case: the audit says yes, but a date or amount is wrong
        "passed_but_wrong": share([not p["money_page"] for p in passed]),
        "empty_pages_right": share([p["parsed"] and not p["n_pred"] for p in pages if not p["rows"]]),
    }


def _parts(pages: List[dict], key: str) -> Tuple[int, int]:
    """One headline figure as (top, bottom), so that groups can be added up."""
    if key == "page_money":
        full = [p for p in pages if p["rows"]]
        return sum(p["money_page"] for p in full), len(full)
    want = set({"money": MONEY, "all": ALL}[key])
    rows = [r for p in pages for r in p["rows"]]
    return 2 * sum(r["right"] >= want for r in rows), len(rows) + sum(p["n_pred"] for p in pages)


def interval(pages: List[dict], key: str, n: int = 2000) -> Optional[Tuple[float, float]]:
    """95% bootstrap interval. Draws whole statements, and all styles of one seed
    together, because they hold the same transactions. None with under 10 groups:
    the outside set has only 5 statements, too few for an honest interval."""
    groups = defaultdict(list)
    for p in pages:
        groups[p["page"].get("seed", p["page"]["template"])].append(p)
    if len(groups) < 10:
        return None
    parts = [_parts(g, key) for g in groups.values()]
    rng = random.Random(0)
    draws = (rng.choices(parts, k=len(parts)) for _ in range(n))
    xs = sorted(sum(top for top, _ in d) / bottom for d in draws if (bottom := sum(b for _, b in d)))
    return (xs[int(0.025 * len(xs))], xs[int(0.975 * len(xs))]) if xs else None


def score(pages: List[dict], answers: Dict[str, str]) -> List[dict]:
    unknown = set(answers) - {p["id"] for p in pages}
    if unknown:
        raise ValueError(f"{len(unknown)} answers are for pages not in this set, e.g. {sorted(unknown)[:3]}")
    return [score_page(p, answers.get(p["id"], "")) for p in pages]


def read_answers(path) -> Dict[str, str]:
    out = {}
    for a in read_jsonl(path):
        if a["id"] in out:
            raise ValueError(f"two answers for {a['id']}")
        out[a["id"]] = a["output"]
    return out


def _pct(x: Optional[float]) -> str:
    return "-" if x is None else f"{100 * x:.1f}"


def report(scored: List[dict], train_merchants: Optional[set] = None) -> str:
    s = summarise(scored)
    out = [f"{s['pages']} pages, {s['rows']} label rows. All figures are percentages.", ""]
    for title, keys in (("Format", ("parsed", "valid")), ("Rows (F1)", ("row_found", "money", "all")),
                        ("Fields (F1)", FIELDS),
                        ("Pages", ("page_money", "page_reconciles", "passed_but_wrong", "empty_pages_right"))):
        out.append(title)
        for k in keys:
            ci = interval(scored, k) if k in ("money", "all", "page_money") else None
            out.append(f"  {k:22}{_pct(s[k]):>6}" + (f"   95% between {_pct(ci[0])} and {_pct(ci[1])}" if ci else ""))

    out += ["", f"{'group':26}{'pages':>6}{'rows':>7}{'money':>7}{'all':>7}{'merch.':>8}{'categ.':>8}{'reconc.':>9}"]
    groups = defaultdict(list)
    for p in scored:
        groups[p["page"]["template"]].append(p)
        if p["page"]["scan"] is not None:
            groups["scanned pages"].append(p)
        if len(p["page"]["openings"]) > 1:
            groups["two accounts on page"].append(p)
    for name, ps in groups.items():
        g = summarise(ps)
        out.append(f"{name:26}{g['pages']:6}{g['rows']:7}" + "".join(
            f"{_pct(g[k]):>{w}}" for k, w in (("money", 7), ("all", 7), ("clean_merchant", 8), ("category", 8), ("page_reconciles", 9))))

    # Per kind of row there are no "invented rows", so this is the share of label rows.
    kinds = defaultdict(list)
    for r in (r for p in scored for r in p["rows"]):
        kinds["mode " + r["label"]["payment_mode"]].append(r)
        if train_merchants is not None and r["label"]["clean_merchant"]:
            seen = norm("clean_merchant", r["label"]["clean_merchant"]) in train_merchants
            kinds["merchant seen in training" if seen else "merchant new"].append(r)
    out += ["", f"{'share of label rows right':32}{'rows':>6}{'money':>7}{'mode':>7}{'merch.':>8}{'categ.':>8}"]
    for name, rs in sorted(kinds.items()):
        part = lambda want: sum(r["right"] >= want for r in rs) / len(rs)
        out.append(f"{name:32}{len(rs):6}{_pct(part(set(MONEY))):>7}{_pct(part({'payment_mode'})):>7}"
                   f"{_pct(part({'clean_merchant'})):>8}{_pct(part({'category'})):>8}")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("set", choices=SETS)
    ap.add_argument("answers", help="jsonl with id and output")
    a = ap.parse_args()
    pages, answers = load_set(a.set), read_answers(a.answers)
    missing = len(pages) - len(answers)
    if missing:
        print(f"WARNING: {missing} of {len(pages)} pages have no answer and count as wrong\n")
    train = FINAL / "train" / "pairs.jsonl"
    seen = {norm("clean_merchant", r["clean_merchant"]) for p in read_jsonl(train)
            for r in p["target"]["transactions"]} if train.exists() else None
    print(report(score(pages, answers), seen))


if __name__ == "__main__":
    main()
