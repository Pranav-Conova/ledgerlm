"""Statement pages that hold no transactions. The right answer is an empty list.

Real statements have cover, notice and balance-only pages. Without examples of
them, a model learns that every page has rows and invents some. So most kinds
here carry decoys: dates, amounts and names that are not posted transactions.

Each page carries the name of a bank from templates.py and the account facts of
the statement with the same seed. An unfamiliar header must not be a hint that
the page is empty.
"""
import random
from datetime import date, timedelta
from typing import Callable, Dict, Tuple

from . import catalog as C
from .sampler import Statement
from .templates import _address, _css, _head, _sums, _tr, _us_long, day_end_only, e, fmt, render_pages

BANKS = {
    "us_harborview": "Harborview Bank", "us_larkmoor": "Larkmoor Bank",
    "us_pinecrest": "Pinecrest Bank", "us_redstone": "Redstone Credit Union",
    "us_bramblewood": "Bramblewood Bank", "us_ridgeway": "Ridgeway Savings Bank",
    "uk_northgate": "Northgate Bank", "uk_calderbrook": "Calderbrook Bank",
    "uk_westmere": "Westmere", "uk_ashcombe": "Ashcombe Building Society",
}


def _ccy(st: Statement) -> str:
    return "$" if st.region == "US" else "£"


def _long(st: Statement, d) -> str:
    return _us_long(d) if st.region == "US" else f"{d.day} {d.strftime('%B %Y')}"


def _short(st: Statement, d) -> str:
    return d.strftime("%m/%d/%Y" if st.region == "US" else "%d/%m/%Y")


def summary(st: Statement, rng: random.Random) -> str:
    """Cover page: opening, totals and closing, but no rows."""
    credits, debits = _sums(st)
    c = _ccy(st)
    rows = [(f"Balance on {_long(st, st.period_start)}", fmt(st.opening, c)),
            ("Total money in", fmt(credits, c)), ("Total money out", fmt(debits, c)),
            (f"Balance on {_long(st, st.period_end)}", fmt(st.closing, c))]
    if rng.random() < 0.5:
        rows.append(("Interest paid year to date", fmt(round(rng.uniform(0.1, 40), 2), c)))
    return (_address(st) + "<p><b>Account summary</b></p><table>" + "".join(_tr(r, 1) for r in rows) + "</table>"
            + rng.choice(["", "<p>Your transactions start on the next page.</p>"]))


def no_activity(st: Statement, rng: random.Random) -> str:
    """A dormant month: the transaction table is there, with only balance lines."""
    c = rng.choice(["", _ccy(st)])
    first, last = (("Beginning Balance", "Ending Balance") if st.region == "US"
                   else ("BALANCE BROUGHT FORWARD", "BALANCE CARRIED FORWARD"))
    return (_address(st) + "<p><b>Transactions</b></p>"
            + _head([("Date", 15, False), ("Description", 45, False), ("Amount", 20, True), ("Balance", 20, True)])
            + _tr([_short(st, st.period_start), first, "", fmt(st.opening, c)], 2)
            + _tr([_short(st, st.period_end), last, "", fmt(st.opening, c)], 2) + "</table>"
            + rng.choice(["", "<p>There were no transactions during this statement period.</p>"]))


def daily_balances(st: Statement, rng: random.Random) -> str:
    """Dates and amounts, but they are balances."""
    cells = [(_short(st, date.fromisoformat(r.date)), fmt(r.running_balance))
             for r, last in zip(st.rows, day_end_only(st.rows)) if last]
    h = [f"<p><b>{rng.choice(['Daily ledger balances', 'Daily balance summary', 'End of day balances'])}</b></p>",
         _head([("Date", 20, False), ("Balance", 30, True)])]
    return "".join(h + [_tr(x, 1) for x in cells]) + "</table>"


def scheduled(st: Statement, rng: random.Random) -> str:
    """Upcoming payments: look exactly like rows, but have not happened yet."""
    bills = C.US_ACH_BILLS if st.region == "US" else C.UK_DD_BILLS
    picks = sorted((st.period_end + timedelta(days=rng.randint(1, 28)), m.descriptor, round(rng.uniform(m.lo, m.hi), 2))
                   for m in rng.sample(bills, rng.randint(2, 6)))
    return ("<p><b>Upcoming payments</b><br>These payments are scheduled. They have not been taken from your account.</p>"
            + _head([("Due date", 20, False), ("Payee", 55, False), ("Amount", 25, True)])
            + "".join(_tr([_short(st, d), e(who), fmt(x, _ccy(st))], 1) for d, who, x in picks) + "</table>")


def fees(st: Statement, rng: random.Random) -> str:
    """Price list and a fee totals box."""
    c = _ccy(st)
    items = (["Monthly service fee", "Overdraft fee", "Out-of-network ATM fee", "Stop payment", "Outgoing domestic wire", "Paper statement"]
             if st.region == "US" else
             ["Monthly account fee", "Unpaid transaction fee", "Non-sterling cash fee", "CHAPS payment", "Copy statement", "Stopping a cheque"])
    picks = rng.sample(items, rng.randint(3, 6))
    return ("<p><b>Fees and charges</b></p>" + _head([("Service", 70, False), ("Price", 30, True)])
            + "".join(_tr([x, fmt(rng.choice([0, 2.5, 3, 5, 12, 15, 25, 30, 34]), c)], 1) for x in picks) + "</table>"
            + _head([("Fee totals", 40, False), ("Total for this period", 30, True), ("Total year to date", 30, True)])
            + _tr(["Total overdraft fees", fmt(0, c), fmt(rng.choice([0, 0, 34, 68]), c)], 2)
            + _tr(["Total returned item fees", fmt(0, c), fmt(0, c)], 2) + "</table>")


US_TERMS = [
    "In case of errors or questions about your electronic transfers, telephone us or write to us as soon as you can. "
    "We must hear from you no later than 60 days after we sent you the first statement on which the error appeared.",
    "Tell us your name and account number, describe the transfer you are unsure about, and tell us the dollar amount of the suspected error.",
    "If we take more than 10 business days to complete our investigation, we will credit your account for the amount you think is in error.",
    "To balance your checkbook, list all deposits not shown on this statement, then subtract all checks and withdrawals still outstanding.",
    "Deposits are insured up to $250,000 per depositor, for each ownership category.",
    "Please notify us immediately if your card is lost or stolen, or if your address has changed.",
]
UK_TERMS = [
    "If you think there is a mistake on your statement, please tell us straight away. In most cases we must hear from you within 13 months of the payment.",
    "Your eligible deposits are protected by the Financial Services Compensation Scheme. Please ask us for the current limit.",
    "If you use an arranged overdraft, interest is charged daily and taken from your account once a month.",
    "When you use your card abroad, we convert the payment to sterling using the card scheme exchange rate on the day it is processed.",
    "If you are not happy with our service, please let us know. You may be able to refer your complaint to the Financial Ombudsman Service.",
    "Please tell us as soon as possible if your card is lost or stolen, or if you have moved home.",
]


def terms(st: Statement, rng: random.Random) -> str:
    pool = US_TERMS if st.region == "US" else UK_TERMS
    return "<p><b>Important information</b></p>" + "".join(f"<p>{e(x)}</p>" for x in rng.sample(pool, rng.randint(3, 6)))


def blank(st: Statement, rng: random.Random) -> str:
    return "<p>" + rng.choice(["This page is intentionally left blank.", "This page has been left blank intentionally."]) + "</p>"


KINDS: Dict[str, Callable[[Statement, random.Random], str]] = {
    "summary": summary, "no_activity": no_activity, "daily_balances": daily_balances,
    "scheduled": scheduled, "fees": fees, "terms": terms, "blank": blank,
}


def render_info(template: str, st: Statement, rng: random.Random) -> Tuple[bytes, str]:
    """One page with no transactions, in the name of the template's bank."""
    kind = rng.choice(list(KINDS))
    css = _css(rng.choice(["sans-serif", "serif"]), rng.choice([8, 8.5, 9]))
    sort = f"Sort code {st.sort_code} &nbsp; " if st.sort_code else ""
    total = rng.randint(2, 6)
    page = 1 if kind in ("summary", "no_activity") else rng.randint(2, total)
    head = (f'<p><span class="bank">{BANKS[template]}</span><br>'
            f"{_long(st, st.period_start)} to {_long(st, st.period_end)}<br>"
            f'{sort}Account number {st.account_no}<br><span class="small">Page {page} of {total}</span></p>')
    # same wording as the transaction pages, so the footer is not a hint either
    note = "This is a synthetic document for testing." if st.region == "US" else "Synthetic document for testing."
    foot = f'<p class="small">{BANKS[template]}. {note}</p>'
    paper = "letter" if st.region == "US" else "a4"
    return render_pages([head + KINDS[kind](st, rng) + foot], css, paper), kind
