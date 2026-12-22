"""Statement templates: Statement -> PDF bytes (one Story per page).

Each template paginates the rows itself, so we know exactly which rows land on
which page. That makes page = training chunk, with a perfect text/target match.

Banks are fictional ("Harborview Bank", "Northgate Bank", "Calderbrook Bank",
"Larkmoor Bank"); layouts follow common
US/UK conventions, not any one bank's design.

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
"""
import html
import io
import random
from datetime import date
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
                     'BGC Bank Giro Credit, VIS Visa, ))) Contactless, TFR Transfer, CHQ Cheque.</p>')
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


class Template(NamedTuple):
    region: str
    render: Callable
    # Target rows in printed order, with balances the page does not print set to
    # null. None = the statement's own rows, every balance printed.
    labels: Optional[Callable[[Statement], List[TransactionRow]]] = None


TEMPLATES: Dict[str, Template] = {
    "us_harborview": Template("US", us_harborview),
    "uk_northgate": Template("UK", uk_northgate),
    "uk_calderbrook": Template("UK", uk_calderbrook, day_end_labels),
    "us_larkmoor": Template("US", us_larkmoor, section_labels),
}
