import json
import random
import re
from collections import Counter
from decimal import Decimal

import pytest

from gen.build import build_info, build_statement, main
from gen.catalog import CATALOG
from gen.info_pages import BANKS, KINDS
from gen.sampler import sample_statement
from gen.templates import HELD_OUT, TEMPLATES, US_SECTIONS, us_section
from ledgerlm.audit import audit_rows, by_account
from ledgerlm.schema import CategoryEnum, TransactionRow
from typing import get_args

CATS = set(get_args(CategoryEnum))


@pytest.mark.parametrize("region", ["US", "UK"])
def test_statement_reconciles_from_opening(region):
    for seed in range(20):
        st = sample_statement(region, random.Random(seed))
        res = audit_rows(st.rows, st.opening, st.closing)
        assert res.reconciled, (region, seed, res.mismatches[:1])


@pytest.mark.parametrize("region", ["US", "UK"])
def test_same_seed_same_statement(region):
    a = sample_statement(region, random.Random(7))
    b = sample_statement(region, random.Random(7))
    assert a.rows == b.rows and a.opening == b.opening


def test_rows_sorted_and_inside_period():
    st = sample_statement("UK", random.Random(3))
    dates = [r.date for r in st.rows]
    assert dates == sorted(dates)
    assert st.period_start.isoformat() <= dates[0] and dates[-1] <= st.period_end.isoformat()


def test_catalog_categories_are_valid():
    for region in CATALOG.values():
        for group in region.values():
            for m in group:
                assert m.category in CATS, m
                assert 0 < m.lo <= m.hi, m


def test_label_conventions():
    rows = [r for s in range(30) for reg in ("US", "UK")
            for r in sample_statement(reg, random.Random(s)).rows]
    for r in rows:
        if r.payment_mode == "CARD":
            assert r.reference_id is None
        if r.payment_mode in ("ACH", "ZELLE", "CHECK", "DIRECT_DEBIT", "FASTER_PAYMENT", "WIRE", "CHAPS"):
            assert r.reference_id and r.reference_id in r.raw_narration
        if r.category == "Tax_Government":
            assert r.tax_deductible_flag
        if r.payment_mode == "FASTER_PAYMENT":
            # initial only on the line -> initial only in the label
            assert len(r.clean_merchant.split()[0]) == 1
    modes = Counter(r.payment_mode for r in rows)
    for m in ["CARD", "ACH", "DIRECT_DEBIT", "BACS"]:
        assert modes[m] > 0


def test_no_square_prefix_on_chains():
    rows = [r for s in range(60) for r in sample_statement("US", random.Random(s)).rows]
    assert not any("SQ *UBER" in r.raw_narration or "TST* UBER" in r.raw_narration for r in rows)


@pytest.mark.parametrize("template", ["us_harborview", "uk_northgate", "us_redstone", "uk_ashcombe", "us_ridgeway"])
def test_build_gates_pass_and_pages_chain(template):
    for seed in range(3):
        _, pairs, stmt = build_statement(template, seed)
        assert sum(len(p["target"]["transactions"]) for p in pairs) == len(stmt["rows"])
        # each page opens on the previous page's last balance
        for prev, cur in zip(pairs, pairs[1:]):
            last = prev["target"]["transactions"][-1]["running_balance"]
            assert Decimal(cur["opening_balance"]) == Decimal(str(last))
        assert all(len(p["target"]["transactions"]) <= 25 for p in pairs)


def test_us_page_text_has_year_in_header():
    # MM/DD rows have no year; the period header on every page must supply it
    _, pairs, stmt = build_statement("us_harborview", 1)
    year = stmt["period"][0][:4]
    assert all(year in p["input"] for p in pairs)


def test_uk_blank_repeat_dates():
    _, pairs, _ = build_statement("uk_northgate", 2)
    for p in pairs:
        rows = p["target"]["transactions"]
        days = [r["date"] for r in rows]
        printed = [ln for ln in p["input"].splitlines() if re.match(r"\s*\d\d [A-Z][a-z]{2} \d\d ", ln)]
        assert len(printed) == len(set(days))   # one printed date per distinct day


def test_day_end_balances_only():
    nulls = 0
    for seed in range(8):
        _, pairs, stmt = build_statement("uk_calderbrook", seed)
        rows = stmt["rows"]
        for i, r in enumerate(rows):
            day_end = i == len(rows) - 1 or rows[i + 1]["date"] != r["date"]
            assert (r["running_balance"] is not None) == day_end
        nulls += sum(r["running_balance"] is None for r in rows)
        assert sum((p["target"]["transactions"] for p in pairs), []) == rows

        for p in pairs:
            assert stmt["period"][0][:4] in p["input"]      # year is only in the header
            # money strings in the table = brought fwd + carried fwd + one amount
            # per row + one balance per non-null row. A leaked balance adds one.
            table = p["input"].split("BALANCE BROUGHT")[1]
            money = re.findall(r"\d[\d,]*\.\d\d\b", table)
            page = p["target"]["transactions"]
            assert len(money) == 2 + len(page) + sum(r["running_balance"] is not None for r in page)
    assert nulls > 50


@pytest.mark.parametrize("template", ["uk_calderbrook", "us_larkmoor", "us_pinecrest"])
def test_null_balance_pages_chain_through_audit(template):
    for seed in range(8):
        _, pairs, stmt = build_statement(template, seed)
        carry = Decimal(stmt["opening_balance"])
        for p in pairs:
            assert Decimal(p["opening_balance"]) == carry
            rows = [TransactionRow(**r) for r in p["target"]["transactions"]]
            carry = audit_rows(rows, carry).last_balance
        assert carry == Decimal(stmt["closing_balance"])


def test_sectioned_statement_rows_sit_under_their_heading():
    unsigned = 0
    for seed in range(12):
        _, pairs, stmt = build_statement("us_larkmoor", seed)
        original = sample_statement("US", random.Random(seed)).rows
        key = lambda r: (r["date"], r["raw_narration"], r["debit"], r["credit"])
        assert sorted(map(key, stmt["rows"])) == sorted(key(r.model_dump()) for r in original)
        assert all(r["running_balance"] is None for r in stmt["rows"])

        for p in pairs:
            # read the page as a person would: heading -> direction of the rows under it
            section, seen = None, []
            for ln in p["input"].splitlines():
                name = ln.strip().removesuffix(" - continued")
                if name in US_SECTIONS:
                    section = US_SECTIONS.index(name)
                elif name == "Daily ledger balances":
                    break
                elif section is not None and (m := re.match(r"\s*(\d\d)/(\d\d)/(\d\d) .* (-?)([\d,]+\.\d\d)$", ln)):
                    mo, d, y, sign, amt = m.groups()
                    seen.append((section, f"20{y}-{mo}-{d}", float(amt.replace(",", ""))))
                    unsigned += section > 0 and not sign
            want = [TransactionRow(**r) for r in p["target"]["transactions"]]
            assert seen == [(us_section(r), r.date, r.debit or r.credit) for r in want]
    assert unsigned > 0         # some statements give direction by heading only


def test_overdraft_stays_shallow():
    lows = [min(Decimal(str(r.running_balance)) for r in sample_statement(reg, random.Random(s)).rows)
            for s in range(100) for reg in ("US", "UK")]
    assert min(lows) >= Decimal("-500")
    assert sum(l < 0 for l in lows) > 10        # but overdrafts do occur


def _num(s):
    return float(s.replace(",", ""))


def _rows(pairs):
    return [r for p in pairs for r in p["target"]["transactions"]]


def _read(pairs, pattern):
    """Regex groups of every matching line, in printed order."""
    return [m.groups() for p in pairs for ln in p["input"].splitlines() if (m := re.match(pattern, ln))]


@pytest.mark.parametrize("template", [*TEMPLATES, *HELD_OUT])
def test_every_template_builds(template):
    for seed in range(100, 110):
        _, pairs, stmt = build_statement(template, seed)     # raises if a gate fails
        # a page that lists one account leaves `account` null; the statement record never does
        drop = lambda rows: [{**r, "account": None} for r in rows]
        assert drop(_rows(pairs)) == drop(stmt["rows"])
        assert [p["page"] for p in pairs] == list(range(1, len(pairs) + 1))
        for p in pairs:                                      # every narration word is on the page
            split = lambda s: set(re.split(r"[\s/-]+", s))    # lines may wrap after - or /
            words = split(p["input"])
            for r in p["target"]["transactions"]:
                assert split(r["raw_narration"]) <= words | {""}


def test_held_out_template_is_not_in_the_default_build(tmp_path):
    assert not set(HELD_OUT) & set(TEMPLATES)
    main(["--n", "1", "--out", str(tmp_path)])
    text = (tmp_path / "pairs.jsonl").read_text(encoding="utf8")
    assert all(f'"template": "{t}"' in text for t in TEMPLATES)
    assert not any(t in text for t in HELD_OUT)


def test_newest_first_pages_chain_backwards():
    for seed in range(8):
        _, pairs, stmt = build_statement("uk_westmere", seed)
        dates = [r["date"] for r in stmt["rows"]]
        assert dates == sorted(dates, reverse=True) and stmt["newest_first"]
        carry = Decimal(stmt["opening_balance"])
        for p in reversed(pairs):
            assert Decimal(p["opening_balance"]) == carry
            rows = [TransactionRow(**r) for r in reversed(p["target"]["transactions"])]
            res = audit_rows(rows, carry)
            assert res.verified
            carry = res.last_balance
        assert carry == Decimal(stmt["closing_balance"])
        seen = _read(pairs, r"\s*(\d\d)/(\d\d)/(\d{4}) .* ([+-]?)([\d,]+\.\d\d) +-?[\d,]+\.\d\d$")
        assert [(f"{y}-{m}-{d}", sign == "-", _num(x)) for d, m, y, sign, x in seen] == \
               [(r["date"], r["debit"] > 0, r["debit"] or r["credit"]) for r in stmt["rows"]]


def test_post_date_is_the_label_not_the_effective_date():
    differ, styles = 0, set()
    for seed in range(12):
        _, pairs, stmt = build_statement("us_redstone", seed)
        seen = _read(pairs, r"\s*[A-Z][a-z]{2} (\d\d) +[A-Z][a-z]{2} (\d\d) .* (\(?)([\d,]+\.\d\d)([)-]?) +\(?[\d,]+\.\d\d[)-]?$")
        assert [(int(post), bool(end), _num(x)) for post, _, _, x, end in seen] == \
               [(int(r["date"][8:]), r["debit"] > 0, r["debit"] or r["credit"]) for r in stmt["rows"]]
        differ += sum(post != eff for post, eff, *_ in seen)
        styles |= {end for *_, end in seen}
    assert differ > 50 and styles == {"", ")", "-"}


def test_pinecrest_prints_credits_left_of_debits():
    for seed in range(8):
        _, pairs, _ = build_statement("us_pinecrest", seed)
        for p in pairs:
            ends = {"c": [], "d": []}
            rows = iter(p["target"]["transactions"])
            for ln in p["input"].splitlines():
                if re.match(r" ?\d{1,2}/\d{1,2} ", ln):
                    r = next(rows)
                    x = f"{r['debit'] or r['credit']:,.2f}"
                    balances = re.findall(r"-?[\d,]+\.\d\d", ln)
                    assert (len(balances) == 2) == (r["running_balance"] is not None)
                    ends["c" if r["credit"] else "d"].append(ln.index(" " + x) + len(x))
            assert next(rows, None) is None
            if ends["c"] and ends["d"]:
                assert max(ends["c"]) < min(ends["d"])


def test_extractor_expands_ligatures():
    # MuPDF draws "Eff." with a single "ff" glyph; the text must have two letters
    _, pairs, _ = build_statement("us_redstone", 3)
    assert all("Eff. Date" in p["input"] for p in pairs)


def test_worded_types_replace_codes():
    _, pairs, stmt = build_statement("uk_ashcombe", 4)
    raws = [r["raw_narration"] for r in stmt["rows"]]
    assert any(x.startswith("Direct debit ") for x in raws)
    assert not any(re.match(r"(DD|VIS|SO|FPO|BGC|\)\)\)) ", x) for x in raws)


def test_held_out_direction_comes_from_dr_cr():
    _, pairs, stmt = build_statement("us_ridgeway", 5)
    seen = _read(pairs, r"\s*\d\d-(\d\d) .* ([\d,]+\.\d\d) (DR|CR) +[\d,]+\.\d\d (?:DR|CR)$")
    assert [(int(d), _num(x), s == "DR") for d, x, s in seen] == \
           [(int(r["date"][8:]), r["debit"] or r["credit"], r["debit"] > 0) for r in stmt["rows"]]


def test_info_pages_have_empty_targets_and_decoys():
    kinds = Counter()
    for t in [*TEMPLATES, *HELD_OUT]:
        for seed in range(20):
            _, [p], stmt = build_info(t, seed)
            assert p["target"] == {"transactions": []} and stmt is None
            assert BANKS[t] in p["input"]
            kinds[p["kind"]] += 1
            if p["kind"] not in ("terms", "blank"):       # amounts are there to tempt the model
                assert re.search(r"\d\.\d\d", p["input"])
    assert set(kinds) == set(KINDS)


def test_info_page_banks_match_the_transaction_pages():
    # otherwise the bank name would give away that a page is empty
    for t in [*TEMPLATES, *HELD_OUT]:
        page, info = build_statement(t, 0)[1][0]["input"], build_info(t, 0)[1][0]["input"]
        assert BANKS[t] in page
        us_note = "This is a synthetic document for testing."
        assert (us_note in page) == (us_note in info)


def test_build_mixes_in_info_pages(tmp_path):
    main(["--n", "8", "--info-every", "4", "--templates", "us_redstone", "--out", str(tmp_path)])
    pairs = [json.loads(x) for x in open(tmp_path / "pairs.jsonl", encoding="utf8")]
    assert sum(p["kind"] != "transactions" for p in pairs) == 2
    assert all((p["kind"] == "transactions") == bool(p["target"]["transactions"]) for p in pairs)
    assert len({p["id"] for p in pairs}) == len(pairs)
    assert len(open(tmp_path / "statements.jsonl", encoding="utf8").readlines()) == 8


@pytest.mark.parametrize("region, mode, n_styles", [("US", "WIRE", 4), ("UK", "CHAPS", 2)])
def test_high_value_payments_are_common_and_varied(region, mode, n_styles):
    rows = [r for s in range(100) for r in sample_statement(region, random.Random(s)).rows]
    hits = [r for r in rows if r.payment_mode == mode]
    assert len(hits) >= 40
    assert min(sum(r.credit > 0 for r in hits), sum(r.debit > 0 for r in hits)) >= 10
    assert len({r.raw_narration.split()[0] for r in hits} - {"Outgoing"}) == n_styles
    for r in hits:
        assert r.clean_merchant.upper() in r.raw_narration.upper()
        if r.category != "Transfer":
            assert r.category == ("Other_Income" if r.credit else "Other")
    fees = [r for r in rows if r.raw_narration.upper().endswith("FEE") and mode in r.raw_narration.upper()]
    assert fees and all((r.payment_mode, r.category) == ("OTHER", "Bank_Fees") for r in fees)


def test_account_is_given_only_where_a_page_lists_two():
    mixed = single_second = 0
    for seed in range(30):
        _, pairs, stmt = build_statement("us_bramblewood", seed)
        first, second = (a["account"] for a in stmt["accounts"])
        assert [r["account"] for r in stmt["rows"]] == \
               [a["account"] for a in stmt["accounts"] for _ in range(a["rows"])]
        todo = iter(stmt["rows"])
        for p in pairs:
            rows = p["target"]["transactions"]
            owners = [next(todo)["account"] for _ in rows]
            if len(set(owners)) == 2:
                mixed += 1
                assert [r["account"] for r in rows] == owners
                # the heading above the rows is the only thing that tells them apart
                cut = [i for i, ln in enumerate(p["input"].splitlines()) if second in ln][-1]
                below = "\n".join(p["input"].splitlines()[cut:])
                for r in rows:
                    line = f"{r['running_balance']:,.2f}"
                    assert r["account"] == first or line in below
            else:
                single_second += owners[0] == second
                assert {r["account"] for r in rows} == {None}
            assert list(p["openings"]) == list(dict.fromkeys(owners))
            assert first in p["input"]                   # the header always names the primary account
    assert mixed >= 20 and single_second >= 1


def test_each_account_has_its_own_balance_chain():
    for seed in range(20):
        _, pairs, stmt = build_statement("us_bramblewood", seed)
        groups = by_account(TransactionRow(**r) for r in stmt["rows"])
        for a in stmt["accounts"]:
            res = audit_rows(groups[a["account"]], a["opening_balance"], a["closing_balance"])
            assert res.verified and res.checked == a["rows"]
        # mixing the two chains must fail, or the audit could not tell the accounts apart
        assert not audit_rows((r for g in groups.values() for r in g), stmt["opening_balance"]).reconciled


def test_second_account_does_not_change_the_first():
    a, b = build_statement("us_bramblewood", 3)[2], build_statement("us_harborview", 3)[2]
    n = a["accounts"][0]["rows"]
    assert [{**r, "account": None} for r in a["rows"][:n]] == b["rows"]


def test_other_templates_never_name_an_account():
    for t in TEMPLATES:
        if t != "us_bramblewood":
            _, pairs, stmt = build_statement(t, 1)
            assert all(r["account"] is None for r in _rows(pairs) + stmt["rows"])
            assert len(stmt["accounts"]) == 1
