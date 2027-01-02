"""The scorer: a perfect answer gets 100%, and each kind of damage costs what it should."""
import copy
import json

import pytest

from eval import outside, score, sets
from gen.build import build_info, build_statement
from ledgerlm.prompt import RULES, SYSTEM, answer_text, build_messages
from ledgerlm.schema import TransactionRow

PAGES = [p for t in ("us_harborview", "uk_westmere", "us_larkmoor", "us_bramblewood") for p in build_statement(t, 3)[1]]
PAGES += build_info("us_harborview", 3)[1]
ONE = PAGES[0]


def run(pages, change=lambda p, rows: rows):
    answers = {p["id"]: answer_text({"transactions": change(p, copy.deepcopy(p["target"]["transactions"]))}) for p in pages}
    return score.summarise(score.score(pages, answers))


def test_perfect_answer():
    s = run(PAGES)
    assert s.pop("passed_but_wrong") == 0
    assert {k: v for k, v in s.items() if k not in ("pages", "rows") and v != 1} == {}


def test_missing_row_and_invented_row_both_cost():
    n = len(ONE["target"]["transactions"])
    fewer, more = run([ONE], lambda p, r: r[:-1]), run([ONE], lambda p, r: r + [{**r[0], "raw_narration": "TOTAL", "debit": 9999.99, "credit": 0.0}])
    assert fewer["all"] == pytest.approx(2 * (n - 1) / (2 * n - 1))
    assert more["all"] == pytest.approx(2 * n / (2 * n + 1))
    assert fewer["page_money"] == more["page_money"] == 0
    assert fewer["page_reconciles"] == more["page_reconciles"] == 0


def test_a_missing_first_row_does_not_shift_the_rest():
    n = len(ONE["target"]["transactions"])
    assert run([ONE], lambda p, r: r[1:])["all"] == pytest.approx(2 * (n - 1) / (2 * n - 1))


@pytest.mark.parametrize("field,value", [("date", "2001-01-01"), ("debit", 1.23), ("clean_merchant", "Wrong"),
                                         ("category", "Education"), ("reference_id", "X1"), ("account", "1")])
def test_one_wrong_field_costs_only_that_field(field, value):
    n = len(ONE["target"]["transactions"])
    s = run([ONE], lambda p, r: [{**r[0], field: value}, *r[1:]])
    assert s[field] == s["all"] == pytest.approx((n - 1) / n)
    assert s["row_found"] == 1
    assert all(s[f] == 1 for f in score.FIELDS if f != field)


def test_wrong_date_passes_the_audit_and_is_reported():
    s = run([ONE], lambda p, r: [{**r[0], "date": "2001-01-01"}, *r[1:]])
    assert s["page_reconciles"] == 1 and s["passed_but_wrong"] == 1


def test_mixed_up_accounts_fail_the_audit():
    two = [p for seed in range(12) for p in build_statement("us_bramblewood", seed)[1] if len(p["openings"]) > 1]
    assert two
    assert run(two)["page_reconciles"] == 1
    assert run(two, lambda p, r: [{**x, "account": None} for x in r])["page_reconciles"] == 0


def test_empty_page():
    empty = PAGES[-1]
    assert run([empty])["empty_pages_right"] == 1
    assert run([empty], lambda p, r: [ONE["target"]["transactions"][0]])["empty_pages_right"] == 0
    assert score.summarise(score.score([empty], {}))["empty_pages_right"] == 0      # no answer is not "no rows"


def test_no_answer_counts_as_wrong():
    s = score.summarise(score.score(PAGES, {}))
    assert s["parsed"] == s["valid"] == s["all"] == s["page_reconciles"] == 0
    with pytest.raises(ValueError):
        score.score(PAGES, {"not-a-page": "{}"})


def test_read_output():
    good = answer_text(ONE["target"])
    assert score.read_output(good)[1:] == (True, True)
    rows, parsed, valid = score.read_output(f"Here you go:\n```json\n{good}\n```")
    assert (len(rows), parsed, valid) == (len(ONE["target"]["transactions"]), True, False)
    assert score.read_output(json.dumps(ONE["target"]["transactions"]))[1:] == (True, False)     # a bare list
    for bad in ("", None, "sorry", good[:-20], '{"rows":[]}', "[" * 100000, '{"transactions":[{"debit":NaN}]}'):
        assert score.read_output(bad) == ([], False, False)
    assert score.read_output('{"transactions":[1,null]}') == ([{}, {}], True, False)
    text_amount = good.replace('"credit":0.0', '"credit":"0.00"', 1)
    assert score.read_output(text_amount)[1:] == (True, False)


def test_junk_values_do_not_crash():
    for junk in (None, True, [], {}, "abc", "1e999", 1e308, -5):
        s = run([ONE], lambda p, r: [{k: junk for k in x} for x in r])
        assert s["all"] == 0


@pytest.mark.parametrize("field,a,b,same", [
    ("clean_merchant", "McDonald's", "MCDONALDS", True), ("clean_merchant", "", None, True),
    ("clean_merchant", "Shell", "Shell Oil", False),
    ("raw_narration", "PAY- PAL 12", "pay-pal 12", True), ("reference_id", None, "", True),
    ("debit", 4.5, "4.50", True), ("debit", 4.5, "£4.50", True), ("debit", 4.5, "€4.50", True), ("debit", 1234.5, "1,234.50", True), ("debit", 0.0, None, True), ("debit", 4.5, 4.51, False),
    ("running_balance", None, 0.0, False), ("date", "2024-01-05", "05/01/2024", False),
])
def test_norm(field, a, b, same):
    assert (score.norm(field, a) == score.norm(field, b)) is same


def test_accepted_answers_and_missing_year():
    page = copy.deepcopy(ONE)
    page["accept"] = [{} for _ in page["target"]["transactions"]]
    page["accept"][0] = {"clean_merchant": ["Other Name", ""]}
    for name, right in (("other name", 1), ("", 1), ("Third", 0)):
        s = run([page], lambda p, r: [{**r[0], "clean_merchant": name}, *r[1:]])
        assert (s["clean_merchant"] == 1) == right
    wrong_year = lambda p, r: [{**x, "date": "1999" + x["date"][4:]} for x in r]
    assert run([page], wrong_year)["date"] == 0
    assert run([{**page, "year_on_page": False}], wrong_year)["date"] == 1


@pytest.mark.skipif(not (outside.PDF_DIR / "bsb-005-statement.pdf").exists(), reason="run python -m eval.outside --fetch")
def test_outside_set_scores_100_on_its_own_labels():
    s = run(sets.load_set("outside"))
    assert s["all"] == s["valid"] == s["page_reconciles"] == s["empty_pages_right"] == 1


def test_small_set_is_stable_and_mixed():
    pages = [p for seed in range(8) for p in build_statement("us_bramblewood", seed)[1]] + build_info("us_bramblewood", 0)[1]
    for p in pages:
        p.setdefault("scan", None)
    got = [p["id"] for p in sets.small(pages)]
    assert len(got) == 6 and got == [p["id"] for p in sets.small(pages[::-1])][::-1]
    chosen = [p for p in pages if p["id"] in got]
    assert any(not p["target"]["transactions"] for p in chosen) and any(len(p["openings"]) > 1 for p in chosen)


def test_interval_surrounds_the_score():
    scored = []
    for seed in range(12):          # every third statement loses its last rows
        pages = build_statement("us_harborview", seed)[1]
        scored += score.score(pages, {p["id"]: answer_text({"transactions": p["target"]["transactions"][:-4 if seed % 3 == 0 else None]})
                                      for p in pages})
    for key in ("money", "all", "page_money"):
        top, bottom = score._parts(scored, key)
        value = score.summarise(scored)[key]
        low, high = score.interval(scored, key)
        assert value == pytest.approx(top / bottom) and low < value < high
    assert score.interval(scored[:5], "all") is None        # too few statements


def test_report_runs():
    scored = score.score(PAGES, {ONE["id"]: answer_text(ONE["target"])})
    text = score.report(scored, {score.norm("clean_merchant", "Starbucks")})
    assert "us_bramblewood" in text and "merchant new" in text


def test_prompt():
    for f in TransactionRow.model_fields:
        assert f in SYSTEM and f"- {f}:" in RULES
    m = build_messages("PAGE", "rules", [ONE])
    assert [x["role"] for x in m] == ["system", "user", "assistant", "user"]
    assert m[-1]["content"] == "PAGE" and score.read_output(m[2]["content"])[2]
    assert build_messages("PAGE") == [{"role": "system", "content": SYSTEM}, {"role": "user", "content": "PAGE"}]
