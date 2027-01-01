"""Statement templates: Statement -> PDF bytes (one Story per page).

Each template paginates the rows itself, so we know exactly which rows land on
which page. That makes page = training chunk, with a perfect text/target match.

Banks are fictional; layouts follow common US/UK conventions, not any one
bank's design. TEMPLATES are for training. HELD_OUT is for testing only: never
train on it.

Quirks covered:
  us_harborview  MM/DD dates with no year (year only in the period header),
                 one signed Amount column, Beginning/Ending Balance rows,
                 long ACH lines wrapping onto a second line.
  uk_northgate   "12 Mar 26" dates printed only on the first row of each day,
                 separate Type column (DD, SO, FPO, VIS...), Paid out / Paid in
                 columns, BALANCE BROUGHT/CARRIED FORWARD rows, overdrawn
                 balances printed as "123.45 OD".
  uk_calderbrook balance printed only on the last row of each day (null in the
                 target elsewhere), "12 Mar" dates with the year only in the
                 period header, type code inside the details column, reference
                 on its own line, overdrawn balances printed as "123.45 D".
  us_larkmoor    rows grouped into sections (deposits, withdrawals, checks,
                 fees), so not in date order overall; no balance on any row;
                 MM/DD/YY dates; in half the statements debits carry no minus
                 sign, so only the section heading gives the direction; section
                 totals and a daily balance table that are not transactions.
  us_pinecrest   "1/5" dates with no padding or year, credits column *before*
                 debits, balance only on the last row of each day, totals row.
  us_redstone    two dates a row (post date = the label, effective date is a
                 decoy), "Jan 05" dates, debits as "(45.20)" or "45.20-".
  uk_westmere    newest transaction first, DD/MM/YYYY dates, one signed amount
                 column, period and account details on page 1 only.
  uk_ashcombe    payment type in words on its own line above the details,
                 "05JAN" dates once per day, money in before money out, "£" on
                 every amount.
  us_bramblewood combined statement: a checking and a second account, one after the
                 other, so a page can list both. Every page header names the
                 primary account, which is not always the one the rows belong to.
  us_ridgeway    HELD OUT. MM-DD dates, direction only from a DR/CR suffix.
"""
import html
import io
import random
from datetime import date, timedelta
from decimal import Decimal
from typing import Callable, Dict, List, NamedTuple, Optional, Sequence, Tuple

import pymupdf

from ledgerlm.schema import TransactionRow

from .sampler import Statement

# ---------------------------------------------------------------- formatting

def fmt(x, ccy: str = "") -> str:
    d = Decimal(str(x))
    s = f"{abs(d):,.2f}"
    return ("-" if d < 0 else "") + ccy + s


def e(s: str) -> str:
    return html.escape(s, quote=False)


def paginate(n: int, first_cap: int, cap: int) -> List[Tuple[int, int]]:
    """Split n rows into (start, end) page ranges.

    >>> paginate(30, 10, 25)
    [(0, 10), (10, 30)]
    >>> paginate(5, 10, 25)
    [(0, 5)]
    """
    pages, i, c = [], 0, first_cap
    while i < n:
        pages.append((i, min(n, i + c)))
        i += c
        c = cap
    return pages


def render_pages(pages_html: List[str], css: str, paper: str) -> bytes:
    buf = io.BytesIO()
    writer = pymupdf.DocumentWriter(buf)
    box = pymupdf.paper_rect(paper)
    where = box + (40, 36, -40, -36)
    for h in pages_html:
        story = pymupdf.Story(html=h, user_css=css)
        dev = writer.begin_page(box)
        more, _ = story.place(where)
        story.draw(dev)
        writer.end_page()
        if more:
            writer.close()
            raise OverflowError("page content does not fit")
    writer.close()
    return buf.getvalue()


def _css(font: str, size: float) -> str:
    return f"""
    body {{ font-family: {font}; font-size: {size}pt; }}
    table {{ width: 100%; border-collapse: collapse; }}
    td, th {{ padding: 2px 4px; vertical-align: top; text-align: left; }}
    th {{ font-weight: bold; border-bottom: 1px solid #333; }}
    .r {{ text-align: right; }}
    .small {{ font-size: {size - 1.5}pt; color: #444; }}
    .bank {{ font-size: {size + 6}pt; font-weight: bold; }}
    """


# ---------------------------------------------------------------- US template

def us_harborview(st: Statement, rng: random.Random) -> Tuple[bytes, List[Tuple[int, int]]]:
    rows = st.rows
    font = rng.choice(["sans-serif", "serif"])
    size = rng.choice([8, 8.5, 9])
    first_cap, cap = rng.randint(8, 14), rng.randint(16, 25)
    long = lambda d: f"{d.strftime('%B')} {d.day}, {d.year}"   # %-d is not portable to Windows
    period = f"{long(st.period_start)} through {long(st.period_end)}"
    acct = "0" * (12 - len(st.account_no)) + st.account_no
    deposits = sum(Decimal(str(r.credit)) for r in rows)
    withdrawals = sum(Decimal(str(r.debit)) for r in rows)

    while True:
        ranges = paginate(len(rows), first_cap, cap)
        out = []
        for p, (a, b) in enumerate(ranges):
            h = [f'<p><span class="bank">Harborview Bank</span><br><span class="small">P O Box 18220 Columbus OH 43218</span></p>',
                 f'<p>{e(period)}<br>Account Number: {acct}<br><span class="small">Page {p + 1} of {len(ranges)}</span></p>']
            if p == 0:
                h.append(f'<p>{e(st.holder.upper())}<br>' + "<br>".join(e(x.upper()) for x in st.address) + "</p>")
                h.append('<p><b>CHECKING SUMMARY</b> &nbsp; Harborview Total Checking</p><table>'
                         f'<tr><td>Beginning Balance</td><td class="r">{fmt(st.opening, "$")}</td></tr>'
                         f'<tr><td>Deposits and Additions</td><td class="r">{fmt(deposits)}</td></tr>'
                         f'<tr><td>Withdrawals and Subtractions</td><td class="r">-{fmt(withdrawals)}</td></tr>'
                         f'<tr><td>Ending Balance</td><td class="r">{fmt(st.closing, "$")}</td></tr></table>')
            h.append('<p><b>TRANSACTION DETAIL</b>' + (" (continued)" if p else "") + "</p>")
            t = ['<table><tr><th style="width:12%">DATE</th><th style="width:58%">DESCRIPTION</th>'
                 '<th class="r" style="width:15%">AMOUNT</th><th class="r" style="width:15%">BALANCE</th></tr>']
            if p == 0:
                t.append(f'<tr><td></td><td>Beginning Balance</td><td></td><td class="r">{fmt(st.opening, "$")}</td></tr>')
            for r in rows[a:b]:
                amt = r.credit if r.credit else -r.debit
                md = r.date[5:7] + "/" + r.date[8:10]
                t.append(f'<tr><td>{md}</td><td>{e(r.raw_narration)}</td>'
                         f'<td class="r">{fmt(amt)}</td><td class="r">{fmt(r.running_balance)}</td></tr>')
            if p == len(ranges) - 1:
                t.append(f'<tr><td></td><td>Ending Balance</td><td></td><td class="r">{fmt(st.closing, "$")}</td></tr>')
            t.append("</table>")
            h.append("".join(t))
            h.append('<p class="small">Harborview Bank, N.A. Member FDIC. This is a synthetic document for testing.</p>')
            out.append("".join(h))
        try:
            return render_pages(out, _css(font, size), "letter"), ranges
        except OverflowError:
            first_cap, cap = max(3, first_cap - 2), max(6, cap - 2)


# ---------------------------------------------------------------- UK template

def _uk_bal(x) -> str:
    d = Decimal(str(x))
    return fmt(abs(d)) + (" OD" if d < 0 else "")


def uk_northgate(st: Statement, rng: random.Random) -> Tuple[bytes, List[Tuple[int, int]]]:
    rows = st.rows
    font = rng.choice(["sans-serif", "serif"])
    size = rng.choice([8, 8.5, 9])
    first_cap, cap = rng.randint(8, 14), rng.randint(16, 25)
    ds = lambda d: f"{d.day} {d.strftime('%B %Y')}"
    money_in = sum(Decimal(str(r.credit)) for r in rows)
    money_out = sum(Decimal(str(r.debit)) for r in rows)

    while True:
        ranges = paginate(len(rows), first_cap, cap)
        out = []
        for p, (a, b) in enumerate(ranges):
            bf = st.opening if a == 0 else rows[a - 1].running_balance
            h = [f'<p><span class="bank">Northgate Bank</span><br><span class="small">Your Everyday Current Account</span></p>',
                 f'<p>{e(ds(st.period_start))} to {e(ds(st.period_end))}<br>'
                 f'Sort code {st.sort_code} &nbsp; Account number {st.account_no}<br>'
                 f'<span class="small">Page {p + 1} of {len(ranges)}</span></p>']
            if p == 0:
                h.append(f'<p>{e(st.holder.upper())}<br>' + "<br>".join(e(x.upper()) for x in st.address) + "</p>")
                h.append('<table>'
                         f'<tr><td>Balance on {e(ds(st.period_start))}</td><td class="r">£{_uk_bal(st.opening)}</td></tr>'
                         f'<tr><td>Money in</td><td class="r">£{fmt(money_in)}</td></tr>'
                         f'<tr><td>Money out</td><td class="r">£{fmt(money_out)}</td></tr>'
                         f'<tr><td>Balance on {e(ds(st.period_end))}</td><td class="r">£{_uk_bal(st.closing)}</td></tr></table>')
            h.append("<p><b>Your transactions</b></p>")
            t = ['<table><tr><th style="width:11%">Date</th><th style="width:7%">Type</th>'
                 '<th style="width:46%">Description</th><th class="r" style="width:12%">Paid out</th>'
                 '<th class="r" style="width:12%">Paid in</th><th class="r" style="width:12%">Balance</th></tr>']
            t.append(f'<tr><td></td><td></td><td>BALANCE BROUGHT FORWARD</td><td></td><td></td><td class="r">{_uk_bal(bf)}</td></tr>')
            prev_date = None
            for r, code in zip(rows[a:b], st.type_codes[a:b]):
                d = date.fromisoformat(r.date)
                shown = f"{d.day:02d} {d.strftime('%b %y')}" if r.date != prev_date else ""
                prev_date = r.date
                details = r.raw_narration[len(code) + 1:] if code else r.raw_narration
                t.append(f'<tr><td>{shown}</td><td>{e(code)}</td><td>{e(details)}</td>'
                         f'<td class="r">{fmt(r.debit) if r.debit else ""}</td>'
                         f'<td class="r">{fmt(r.credit) if r.credit else ""}</td>'
                         f'<td class="r">{_uk_bal(r.running_balance)}</td></tr>')
            if p < len(ranges) - 1:
                t.append(f'<tr><td></td><td></td><td>BALANCE CARRIED FORWARD</td><td></td><td></td>'
                         f'<td class="r">{_uk_bal(rows[b - 1].running_balance)}</td></tr>')
            t.append("</table>")
            h.append("".join(t))
            h.append('<p class="small">Northgate Bank plc. Synthetic document for testing. '
                     'Key: DD Direct Debit, SO Standing Order, FPI/FPO Faster Payment in/out, '
                     'BGC Bank Giro Credit, VIS Visa, ))) Contactless, TFR Transfer, CHQ Cheque, CHP CHAPS.</p>')
            out.append("".join(h))
        try:
            return render_pages(out, _css(font, size), "a4"), ranges
        except OverflowError:
            first_cap, cap = max(3, first_cap - 2), max(6, cap - 2)


def day_end_only(rows: Sequence[TransactionRow]) -> List[bool]:
    """True for the last row of each date: the only rows that print a balance."""
    return [i == len(rows) - 1 or rows[i + 1].date != r.date for i, r in enumerate(rows)]


def uk_calderbrook(st: Statement, rng: random.Random) -> Tuple[bytes, List[Tuple[int, int]]]:
    rows = st.rows
    printed = day_end_only(rows)
    font = rng.choice(["sans-serif", "serif"])
    size = rng.choice([8, 8.5, 9])
    first_cap, cap = rng.randint(8, 14), rng.randint(16, 25)
    bal = lambda x: fmt(abs(Decimal(str(x)))) + (" D" if x < 0 else "")
    s, t_ = st.period_start, st.period_end
    period = f"{s.day} {s.strftime('%B')} to {t_.day} {t_.strftime('%B %Y')}"
    paid_in = sum(Decimal(str(r.credit)) for r in rows)
    paid_out = sum(Decimal(str(r.debit)) for r in rows)

    while True:
        ranges = paginate(len(rows), first_cap, cap)
        out = []
        for p, (a, b) in enumerate(ranges):
            bf = st.opening if a == 0 else rows[a - 1].running_balance
            h = ['<p><span class="bank">Calderbrook Bank</span></p>',
                 f'<p><b>Your Statement</b><br>{e(period)}<br>'
                 f'Account name {e(st.holder)} &nbsp; Sortcode {st.sort_code} &nbsp; Account number {st.account_no}<br>'
                 f'<span class="small">Sheet {p + 1} of {len(ranges)}</span></p>']
            if p == 0:
                h.append(f'<p>{e(st.holder)}<br>' + "<br>".join(e(x) for x in st.address) + "</p>")
                h.append('<p><b>Account Summary</b></p><table>'
                         f'<tr><td>Opening Balance</td><td class="r">{bal(st.opening)}</td></tr>'
                         f'<tr><td>Payments In</td><td class="r">{fmt(paid_in)}</td></tr>'
                         f'<tr><td>Payments Out</td><td class="r">{fmt(paid_out)}</td></tr>'
                         f'<tr><td>Closing Balance</td><td class="r">{bal(st.closing)}</td></tr></table>')
            t = ['<table><tr><th style="width:10%">Date</th><th style="width:51%">Payment type and details</th>'
                 '<th class="r" style="width:13%">Paid out</th><th class="r" style="width:13%">Paid in</th>'
                 '<th class="r" style="width:13%">Balance</th></tr>',
                 f'<tr><td></td><td>BALANCE BROUGHT FORWARD</td><td></td><td></td><td class="r">{bal(bf)}</td></tr>']
            prev_date = None
            for r, show in zip(rows[a:b], printed[a:b]):
                d = date.fromisoformat(r.date)
                shown = f"{d.day:02d} {d.strftime('%b')}" if r.date != prev_date else ""
                prev_date = r.date
                details = e(r.raw_narration)
                ref = r.reference_id
                if ref and details.endswith(" " + ref):      # reference on its own line
                    details = details[:-len(ref) - 1] + "<br>" + ref
                t.append(f'<tr><td>{shown}</td><td>{details}</td>'
                         f'<td class="r">{fmt(r.debit) if r.debit else ""}</td>'
                         f'<td class="r">{fmt(r.credit) if r.credit else ""}</td>'
                         f'<td class="r">{bal(r.running_balance) if show else ""}</td></tr>')
            t.append(f'<tr><td></td><td>BALANCE CARRIED FORWARD</td><td></td><td></td>'
                     f'<td class="r">{bal(rows[b - 1].running_balance)}</td></tr></table>')
            h.append("".join(t))
            h.append('<p class="small">Calderbrook Bank plc. Synthetic document for testing. '
                     'D after a balance means the account is overdrawn.</p>')
            out.append("".join(h))
        try:
            return render_pages(out, _css(font, size), "a4"), ranges
        except OverflowError:
            first_cap, cap = max(3, first_cap - 2), max(6, cap - 2)


def day_end_labels(st: Statement) -> List[TransactionRow]:
    return [r if show else _no_balance(r) for r, show in zip(st.rows, day_end_only(st.rows))]


def _no_balance(r: TransactionRow) -> TransactionRow:
    return r.model_copy(update={"running_balance": None})


# ------------------------------------------------- US template, by section

US_SECTIONS = ["Deposits and other credits", "Withdrawals and other debits", "Checks", "Service fees"]


def us_section(r: TransactionRow) -> int:
    """Index into US_SECTIONS."""
    if r.credit:
        return 0
    if r.payment_mode == "CHECK":
        return 2
    return 3 if r.category == "Bank_Fees" else 1


def section_labels(st: Statement) -> List[TransactionRow]:
    """Rows in printed order: by section, by date inside each. No balances."""
    return [_no_balance(r) for r in sorted(st.rows, key=us_section)]   # sort is stable


def us_larkmoor(st: Statement, rng: random.Random) -> Tuple[bytes, List[Tuple[int, int]]]:
    rows = section_labels(st)
    secs = [us_section(r) for r in rows]
    font = rng.choice(["sans-serif", "serif"])
    size = rng.choice([8, 8.5, 9])
    minus = rng.choice(["-", ""])                 # sign on debits, one style per statement
    first_cap, cap = rng.randint(8, 14), rng.randint(16, 25)
    long = lambda d: f"{d.strftime('%B')} {d.day}, {d.year}"
    mdy = lambda iso: f"{iso[5:7]}/{iso[8:10]}/{iso[2:4]}"
    totals = [sum((Decimal(str(r.debit or r.credit)) for r, s in zip(rows, secs) if s == k), Decimal(0))
              for k in range(len(US_SECTIONS))]
    signed = lambda k, x: ("" if k == 0 or not x else minus) + fmt(x)

    # daily balances come from the date-ordered rows, three date/balance pairs a line
    daily = [(mdy(r.date), fmt(r.running_balance))
             for r, last in zip(st.rows, day_end_only(st.rows)) if last]
    dt = ["<p><b>Daily ledger balances</b></p><table><tr>"
          + '<th style="width:14%">Date</th><th class="r" style="width:19%">Balance ($)</th>' * 3 + "</tr>"]
    for i in range(0, len(daily), 3):
        cells = daily[i:i + 3] + [("", "")] * (3 - len(daily[i:i + 3]))
        dt.append("<tr>" + "".join(f'<td>{d}</td><td class="r">{b}</td>' for d, b in cells) + "</tr>")
    daily_html = "".join(dt) + "</table>"

    while True:
        ranges = paginate(len(rows), first_cap, cap)
        out = []
        for p, (a, b) in enumerate(ranges):
            h = [f'<p><span class="bank">Larkmoor Bank</span><br>{e(st.holder.upper())} &nbsp; Account # {st.account_no} '
                 f'&nbsp; {e(long(st.period_start))} to {e(long(st.period_end))}<br>'
                 f'<span class="small">Page {p + 1} of {len(ranges)}</span></p>']
            if p == 0:
                h.append("<p>" + "<br>".join(e(x.upper()) for x in st.address) + "</p>")
                h.append('<p><b>Account summary</b> &nbsp; Larkmoor Everyday Checking</p><table>'
                         f'<tr><td>Beginning balance on {e(long(st.period_start))}</td><td class="r">{fmt(st.opening, "$")}</td></tr>'
                         + "".join(f'<tr><td>{name}</td><td class="r">{signed(k, totals[k])}</td></tr>'
                                   for k, name in enumerate(US_SECTIONS))
                         + f'<tr><td>Ending balance on {e(long(st.period_end))}</td><td class="r">{fmt(st.closing, "$")}</td></tr></table>')
            for k, name in enumerate(US_SECTIONS):
                idx = [i for i in range(a, b) if secs[i] == k]
                if not idx:
                    continue
                cont = " - continued" if idx[0] > 0 and secs[idx[0] - 1] == k else ""
                t = [f"<p><b>{name}{cont}</b></p>",
                     '<table><tr><th style="width:12%">Date</th><th style="width:70%">Description</th>'
                     '<th class="r" style="width:18%">Amount</th></tr>']
                for i in idx:
                    t.append(f'<tr><td>{mdy(rows[i].date)}</td><td>{e(rows[i].raw_narration)}</td>'
                             f'<td class="r">{signed(k, rows[i].debit or rows[i].credit)}</td></tr>')
                if idx[-1] == len(rows) - 1 or secs[idx[-1] + 1] != k:
                    t.append(f'<tr><td colspan="2"><b>Total {name[0].lower() + name[1:]}</b></td>'
                             f'<td class="r">{signed(k, totals[k])}</td></tr>')
                h.append("".join(t) + "</table>")
            if p == len(ranges) - 1:
                h.append(daily_html)
            h.append('<p class="small">Larkmoor Bank, N.A. Member FDIC. This is a synthetic document for testing.</p>')
            out.append("".join(h))
        try:
            return render_pages(out, _css(font, size), "letter"), ranges
        except OverflowError:
            first_cap, cap = max(3, first_cap - 2), max(6, cap - 2)


# ------------------------------------------------------- shared by the layouts below

def _render(rng: random.Random, n: int, paper: str, page: Callable[[int, int, int, int], str]):
    """Pick a font and page sizes, then draw page(p, a, b, n_pages) for each page.
    Retries with fewer rows a page when the content overflows."""
    css = _css(rng.choice(["sans-serif", "serif"]), rng.choice([8, 8.5, 9]))
    first_cap, cap = rng.randint(8, 14), rng.randint(16, 25)
    while True:
        ranges = paginate(n, first_cap, cap)
        try:
            return render_pages([page(p, a, b, len(ranges)) for p, (a, b) in enumerate(ranges)], css, paper), ranges
        except OverflowError:
            first_cap, cap = max(3, first_cap - 2), max(6, cap - 2)


def _head(cols: Sequence[Tuple[str, int, bool]]) -> str:
    """Open a table. cols = (title, width %, right-aligned)."""
    return "<table><tr>" + "".join(
        f'<th{" class=" + chr(34) + "r" + chr(34) if right else ""} style="width:{w}%">{t}</th>'
        for t, w, right in cols) + "</tr>"


def _tr(cells: Sequence[str], n_right: int) -> str:
    """One row of ready-made HTML cells; the last n_right are right-aligned."""
    k = len(cells) - n_right
    return "<tr>" + "".join(f'<td class="r">{c}</td>' if i >= k else f"<td>{c}</td>"
                            for i, c in enumerate(cells)) + "</tr>"


def _sums(st: Statement) -> Tuple[Decimal, Decimal]:
    return (sum((Decimal(str(r.credit)) for r in st.rows), Decimal(0)),
            sum((Decimal(str(r.debit)) for r in st.rows), Decimal(0)))


def _us_long(d: date) -> str:
    return f"{d.strftime('%B')} {d.day}, {d.year}"


def _address(st: Statement) -> str:
    return "<p>" + "<br>".join(e(x) for x in [st.holder, *st.address]) + "</p>"


# ------------------------------------------- US, credits column before debits

def us_pinecrest(st: Statement, rng: random.Random) -> Tuple[bytes, List[Tuple[int, int]]]:
    rows, printed = st.rows, day_end_only(st.rows)
    credits, debits = _sums(st)

    def page(p, a, b, n):
        h = [f'<p><span class="bank">Pinecrest Bank</span><br>Account number: {st.account_no} &nbsp; '
             f'{_us_long(st.period_start)} - {_us_long(st.period_end)} &nbsp; Page {p + 1} of {n}</p>']
        if p == 0:
            h.append(_address(st))
            h.append("<p><b>Statement period activity summary</b></p><table>"
                     + _tr([f"Beginning balance on {st.period_start.month}/{st.period_start.day}", fmt(st.opening, "$")], 1)
                     + _tr(["Deposits/Credits", fmt(credits)], 1)
                     + _tr(["Withdrawals/Debits", "- " + fmt(debits)], 1)
                     + _tr([f"Ending balance on {st.period_end.month}/{st.period_end.day}", fmt(st.closing, "$")], 1)
                     + "</table>")
        h.append("<p><b>Transaction history" + (" (continued)" if p else "") + "</b></p>")
        h.append(_head([("Date", 8, False), ("Description", 50, False), ("Deposits/ Credits", 14, True),
                        ("Withdrawals/ Debits", 14, True), ("Ending daily balance", 14, True)]))
        for r, show in zip(rows[a:b], printed[a:b]):
            h.append(_tr([f"{int(r.date[5:7])}/{int(r.date[8:])}", e(r.raw_narration),
                          fmt(r.credit) if r.credit else "", fmt(r.debit) if r.debit else "",
                          fmt(r.running_balance) if show else ""], 3))
        if b == len(rows):
            h.append(_tr(["", f"Ending balance on {st.period_end.month}/{st.period_end.day}", "", "", fmt(st.closing)], 3))
            h.append(_tr(["", "Totals", fmt(credits, "$"), fmt(debits, "$"), ""], 3))
        h.append('</table><p class="small">Pinecrest Bank, N.A. Member FDIC. This is a synthetic document for testing.</p>')
        return "".join(h)

    return _render(rng, len(rows), "letter", page)


# ------------------------------------------------ US credit union, two dates

def us_redstone(st: Statement, rng: random.Random) -> Tuple[bytes, List[Tuple[int, int]]]:
    rows = st.rows
    neg = rng.choice(["({})", "{}-"])             # one negative style per statement
    num = lambda x: neg.format(fmt(abs(Decimal(str(x))))) if x < 0 else fmt(x)
    md = lambda d: f"{d.strftime('%b')} {d.day:02d}"
    # effective date = when it happened; the label is always the post date
    effective = [date.fromisoformat(r.date) - timedelta(days=rng.choice([0, 0, 1, 2])) for r in rows]
    credits, debits = _sums(st)

    def page(p, a, b, n):
        h = [f'<p><span class="bank">Redstone Credit Union</span><br>Member number {st.account_no}<br>'
             f'Statement period {_us_long(st.period_start)} to {_us_long(st.period_end)}<br>'
             f'<span class="small">Page {p + 1} of {n}</span></p>']
        if p == 0:
            h.append(_address(st))
        h.append("<p><b>SHARE DRAFT CHECKING</b></p>")
        h.append(_head([("Post Date", 10, False), ("Eff. Date", 10, False), ("Transaction Description", 50, False),
                        ("Amount", 15, True), ("New Balance", 15, True)]))
        if p == 0:
            h.append(_tr([md(st.period_start), "", "Previous Balance", "", num(st.opening)], 2))
        for r, eff in zip(rows[a:b], effective[a:b]):
            h.append(_tr([md(date.fromisoformat(r.date)), md(eff), e(r.raw_narration),
                          num(r.credit or -r.debit), num(r.running_balance)], 2))
        if b == len(rows):
            h.append(_tr([md(st.period_end), "", "New Balance", "", num(st.closing)], 2))
        h.append("</table>")
        if b == len(rows):
            h.append(f"<p>Total deposits {fmt(credits)}<br>Total withdrawals {fmt(debits)}</p>")
        h.append('<p class="small">Redstone Credit Union. Federally insured by NCUA. '
                 'This is a synthetic document for testing.</p>')
        return "".join(h)

    return _render(rng, len(rows), "letter", page)


# ------------------------------------------------ UK app export, newest first

def newest_first_labels(st: Statement) -> List[TransactionRow]:
    return st.rows[::-1]


def uk_westmere(st: Statement, rng: random.Random) -> Tuple[bytes, List[Tuple[int, int]]]:
    rows = newest_first_labels(st)
    dmy = lambda d: d.strftime("%d/%m/%Y")
    plus = rng.choice(["+", ""])
    credits, debits = _sums(st)

    def page(p, a, b, n):
        h = []
        if p == 0:
            h.append(f'<p><span class="bank">Westmere</span><br>Personal Account statement<br>'
                     f'{dmy(st.period_start)} - {dmy(st.period_end)}</p>' + _address(st))
            h.append(f"<p>Sort code: {st.sort_code}<br>Account number: {st.account_no}</p><table>"
                     + _tr(["Balance at end of period", "£" + fmt(st.closing)], 1)
                     + _tr(["Total deposits", "+£" + fmt(credits)], 1)
                     + _tr(["Total outgoings", "-£" + fmt(debits)], 1)
                     + _tr(["Balance at start of period", "£" + fmt(st.opening)], 1) + "</table>")
        h.append(_head([("Date", 13, False), ("Description", 57, False),
                        ("(GBP) Amount", 15, True), ("(GBP) Balance", 15, True)]))
        for r in rows[a:b]:
            h.append(_tr([dmy(date.fromisoformat(r.date)), e(r.raw_narration),
                          plus + fmt(r.credit) if r.credit else fmt(-r.debit), fmt(r.running_balance)], 2))
        h.append(f'</table><p class="small">Westmere Bank Ltd. Synthetic document for testing. Page {p + 1} of {n}</p>')
        return "".join(h)

    return _render(rng, len(rows), "a4", page)


# --------------------------------------- UK, payment type spelled out in words

UK_TYPE_WORDS = {
    "VIS": "Visa purchase", ")))": "Contactless payment", "DEB": "Debit card payment",
    "DD": "Direct debit", "SO": "Standing order", "FPI": "Faster payment received",
    "FPO": "Faster payment sent", "BGC": "Bank credit", "ATM": "Cash withdrawal",
    "TFR": "Transfer", "CHQ": "Cheque", "CHAPS": "CHAPS payment", "CHP": "CHAPS payment", "CHG": "Charge", "INT": "Interest",
}


def worded_type_labels(st: Statement) -> List[TransactionRow]:
    """raw_narration starts with the words this layout prints, not the code."""
    return [r.model_copy(update={"raw_narration": UK_TYPE_WORDS[c] + r.raw_narration[len(c):]})
            for r, c in zip(st.rows, st.type_codes)]


def uk_ashcombe(st: Statement, rng: random.Random) -> Tuple[bytes, List[Tuple[int, int]]]:
    rows = worded_type_labels(st)
    gbp = lambda x: fmt(x, "£")
    credits, debits = _sums(st)
    s, t = st.period_start, st.period_end

    def page(p, a, b, n):
        h = [f'<p><span class="bank">Ashcombe Building Society</span><br>FlexiAccount &nbsp; '
             f'Statement period {s.day} {s.strftime("%b %Y")} to {t.day} {t.strftime("%b %Y")}<br>'
             f'Sort code {st.sort_code} &nbsp; Account no {st.account_no} &nbsp; Page {p + 1} of {n}</p>']
        if p == 0:
            h.append(_address(st))
            h.append("<table>" + _tr(["Start balance", gbp(st.opening)], 1) + _tr(["Money in", gbp(credits)], 1)
                     + _tr(["Money out", gbp(debits)], 1) + _tr(["End balance", gbp(st.closing)], 1) + "</table>")
        h.append(_head([("Date", 10, False), ("Transaction", 48, False), ("Money in", 14, True),
                        ("Money out", 14, True), ("Balance", 14, True)]))
        prev = None
        for r, code in zip(rows[a:b], st.type_codes[a:b]):
            word = UK_TYPE_WORDS[code]
            shown = date.fromisoformat(r.date).strftime("%d%b").upper() if r.date != prev else ""
            prev = r.date
            h.append(_tr([shown, f"{word}<br>{e(r.raw_narration[len(word) + 1:])}",
                          gbp(r.credit) if r.credit else "", gbp(r.debit) if r.debit else "",
                          gbp(r.running_balance)], 3))
        h.append('</table><p class="small">Ashcombe Building Society. Synthetic document for testing.</p>')
        return "".join(h)

    return _render(rng, len(rows), "a4", page)


# ------------------------------------------- US, two accounts in one statement

def us_bramblewood(st: Statement, rng: random.Random) -> Tuple[bytes, List[Tuple[int, int]]]:
    accounts = [st, *st.others]
    lines = [(acc, i) for acc in accounts for i in range(len(acc.rows))]
    heading = rng.choice(["{title} - {no}", "{title}<br>Account number: {no}", "{title} (account {no})"])

    def page(p, a, b, n):
        h = [f'<p><span class="bank">Bramblewood Bank</span><br>Combined statement, '
             f'{_us_long(st.period_start)} to {_us_long(st.period_end)}<br>'
             f'Primary account {st.account_no} &nbsp; Page {p + 1} of {n}</p>']
        if p == 0:
            h.append(_address(st))
            h.append(_head([("Your accounts", 40, False), ("Number", 30, False), ("Ending balance", 30, True)])
                     + "".join(_tr([x.title, x.account_no, fmt(x.closing, "$")], 1) for x in accounts) + "</table>")
        for k, (acc, i) in enumerate(lines[a:b]):
            if k == 0 or i == 0:                       # top of the page, or a new account
                h.append("</table>" if k else "")
                h.append("<p><b>" + heading.format(title=acc.title.upper(), no=acc.account_no)
                         + ("" if i == 0 else " - continued") + "</b></p>")
                h.append(_head([("Date", 9, False), ("Description", 49, False), ("Withdrawals", 14, True),
                                ("Deposits", 14, True), ("Balance", 14, True)]))
                if i == 0:
                    h.append(_tr(["", "Opening balance", "", "", fmt(acc.opening)], 3))
            r = acc.rows[i]
            h.append(_tr([date.fromisoformat(r.date).strftime("%m/%d"), e(r.raw_narration), fmt(r.debit) if r.debit else "",
                          fmt(r.credit) if r.credit else "", fmt(r.running_balance)], 3))
            if i == len(acc.rows) - 1:
                h.append(_tr(["", "Closing balance", "", "", fmt(acc.closing)], 3))
        h.append('</table><p class="small">Bramblewood Bank. Member FDIC. This is a synthetic document for testing.</p>')
        return "".join(h)

    return _render(rng, len(lines), "letter", page)


# ------------------------------------------------------ held out: test only

def us_ridgeway(st: Statement, rng: random.Random) -> Tuple[bytes, List[Tuple[int, int]]]:
    rows = st.rows
    drcr = lambda x: fmt(abs(Decimal(str(x)))) + (" DR" if x < 0 else " CR")

    def page(p, a, b, n):
        h = [f'<p><span class="bank">Ridgeway Savings Bank</span><br>Statement of account {st.account_no}<br>'
             f'From {st.period_start.strftime("%m-%d-%Y")} through {st.period_end.strftime("%m-%d-%Y")} '
             f'&nbsp; Page {p + 1}/{n}</p>']
        if p == 0:
            h.append(_address(st))
        h.append(_head([("Date", 10, False), ("Activity", 52, False), ("Amount", 19, True), ("Balance", 19, True)]))
        h.append(_tr(["", "Balance forward", "", drcr(st.opening if a == 0 else rows[a - 1].running_balance)], 2))
        for r in rows[a:b]:
            h.append(_tr([r.date[5:], e(r.raw_narration), drcr(r.credit or -r.debit), drcr(r.running_balance)], 2))
        h.append('</table><p class="small">DR = debit, CR = credit. Ridgeway Savings Bank. Member FDIC. '
                 'This is a synthetic document for testing.</p>')
        return "".join(h)

    return _render(rng, len(rows), "letter", page)


class Template(NamedTuple):
    region: str
    render: Callable
    # Target rows in printed order, with balances the page does not print set to
    # null. None = the statement's own rows, every balance printed.
    labels: Optional[Callable[[Statement], List[TransactionRow]]] = None
    newest_first: bool = False      # printed in reverse date order
    two_accounts: bool = False      # the build adds a second account to the statement


TEMPLATES: Dict[str, Template] = {
    "us_harborview": Template("US", us_harborview),
    "uk_northgate": Template("UK", uk_northgate),
    "uk_calderbrook": Template("UK", uk_calderbrook, day_end_labels),
    "us_larkmoor": Template("US", us_larkmoor, section_labels),
    "us_pinecrest": Template("US", us_pinecrest, day_end_labels),
    "us_redstone": Template("US", us_redstone),
    "uk_westmere": Template("UK", uk_westmere, newest_first_labels, newest_first=True),
    "uk_ashcombe": Template("UK", uk_ashcombe, worded_type_labels),
    "us_bramblewood": Template("US", us_bramblewood, two_accounts=True),
}

# Test only. Not built unless named with --templates.
HELD_OUT: Dict[str, Template] = {
    "us_ridgeway": Template("US", us_ridgeway),
}
