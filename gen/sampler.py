"""Sample one month of realistic transactions with exact labels.

Output is a `Statement`: header facts (holder, period, opening balance) plus a
list of schema-valid `TransactionRow`s whose running balances are computed in
Decimal, so every target reconciles by construction.

Labelling conventions (the model learns these, so they must be consistent):
- raw_narration: all text printed between the date and the amount columns,
  joined left to right with single spaces (UK type code included: "DD BRITISH GAS 85002").
- clean_merchant: the counterparty in normal casing; "" when the line names
  none (checks, ATM, own-account transfers, bank fees, interest).
- payment_mode: the rail the line shows (PayPal pull = ACH, card swipe = CARD).
- reference_id: the bank-printed ID (PPD/WEB ID, trace no., check no., DD
  mandate, FPS id); None for card lines.
  A wire line can print several IDs (IMAD, SRF#, TRN); the label is the TRN.
- category of a wire/CHAPS payment: Transfer for a person (as for Zelle/FPS),
  Other_Income from a firm, Other to a firm. The bank's fee for it is a separate
  row: payment_mode OTHER, category Bank_Fees.
- tax_deductible_flag: True for Tax_Government and catalog `business` merchants.
"""
import math
import random
import string
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import List, Optional, Tuple

from ledgerlm.schema import TransactionRow

from . import catalog as C

CENT = Decimal("0.01")


def money(x: float) -> Decimal:
    return Decimal(str(x)).quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass
class Event:
    day: date
    amount: Decimal          # > 0
    is_credit: bool
    raw: str
    mode: str
    ref: Optional[str]
    merchant: str
    category: str
    business: bool = False
    type_code: str = ""      # UK payment-type column ("DD", "VIS", ...); part of raw


@dataclass
class Statement:
    region: str
    currency: str
    period_start: date
    period_end: date
    opening: Decimal
    rows: List[TransactionRow]
    type_codes: List[str]    # per row, UK templates print it in its own column
    holder: str
    address: List[str]
    account_no: str
    sort_code: str = ""
    meta: dict = field(default_factory=dict)
    title: str = "Checking"                                     # combined statements only
    others: List["Statement"] = field(default_factory=list)     # further accounts on a combined statement

    @property
    def closing(self) -> Decimal:
        return Decimal(str(self.rows[-1].running_balance)) if self.rows else self.opening


class _Gen:
    def __init__(self, region: str, rng: random.Random, start: date, end: date):
        self.region, self.r, self.start, self.end = region, rng, start, end
        self.holder_first = rng.choice(C.FIRST)
        self.holder_last = rng.choice(C.LAST)
        # one bank house-style per statement, as real banks are consistent
        self.card_style = rng.randrange(4)
        self.ach_style = rng.randrange(3)
        self.wire_style = rng.randrange(4)
        self.chaps_code = rng.choice(["CHAPS", "CHP"])
        self.city, self.state = rng.choice(C.US_CITIES)
        self.town = rng.choice(C.UK_TOWNS)
        self.card4 = f"{rng.randrange(10000):04d}"
        self.events: List[Event] = []

    # ---------------------------------------------------------------- helpers
    def digits(self, n: int) -> str:
        return "".join(self.r.choice(string.digits) for _ in range(n))

    def alnum(self, n: int) -> str:
        return "".join(self.r.choice(string.ascii_uppercase + string.digits) for _ in range(n))

    def day(self, lo: int = 1, hi: int = 31) -> date:
        last = (self.end - self.start).days + 1
        d = self.r.randint(max(1, lo), min(hi, last))
        return self.start + timedelta(days=d - 1)

    def amount(self, m: C.Merchant) -> Decimal:
        if m.lo == m.hi:
            return money(m.lo)
        # log-uniform: small purchases are more common than big ones
        v = math.exp(self.r.uniform(math.log(m.lo), math.log(m.hi)))
        return money(v)

    def person(self) -> Tuple[str, str]:
        return self.r.choice(C.FIRST), self.r.choice(C.LAST)

    def add(self, **kw):
        self.events.append(Event(**kw))

    # ---------------------------------------------------------------- US lines
    def us_card(self, m: C.Merchant, d: date, refund: bool = False):
        desc = m.descriptor
        store = f"#{self.digits(self.r.choice([3, 4, 5]))}" if self.r.random() < 0.5 else ""
        # Square/Toast prefixes belong to small independents, never to chains with their own "*"
        if m.category == "Food_Dining" and "*" not in desc and self.r.random() < 0.25:
            desc = self.r.choice(["SQ *", "TST* "]) + desc
        elif "*" not in desc and self.r.random() < 0.05:
            desc, store = "PAYPAL *" + desc.replace(" ", "")[:14], ""
        city, st = (self.city, self.state) if self.r.random() < 0.8 else self.r.choice(C.US_CITIES)
        auth = (d - timedelta(days=self.r.randint(0, 2))).strftime("%m/%d")
        body = " ".join(x for x in [desc, store, city, st] if x)
        s = self.card_style
        if refund:
            raw = f"REFUND {desc} {city} {st}" if s != 1 else f"PURCHASE RETURN AUTHORIZED ON {auth} {desc} {city} {st} CARD {self.card4}"
        elif s == 0:
            raw = body
        elif s == 1:
            raw = f"PURCHASE AUTHORIZED ON {auth} {body} S{self.digits(15)} CARD {self.card4}"
        elif s == 2:
            raw = f"CARD PURCHASE {auth} {body} CARD {self.card4}"
        else:
            raw = f"POS DEBIT {body}"
        self.add(day=d, amount=self.amount(m), is_credit=refund, raw=raw, mode="CARD", ref=None,
                 merchant=m.name, category="Other_Income" if refund else m.category,
                 business=m.business and not refund)

    def us_ach(self, company: str, purpose: str, d: date, amt: Decimal, credit: bool,
               merchant: str, category: str, business: bool = False):
        s = self.ach_style
        if s == 0:
            ref = self.digits(10)
            raw = f"{company} {purpose} PPD ID: {ref}"
        elif s == 1:
            ref = self.digits(15)
            raw = (f"ORIG CO NAME:{company} CO ENTRY DESCR:{purpose} SEC:PPD TRACE#:{ref} "
                   f"EED:{d.strftime('%y%m%d')} IND ID:{self.alnum(9)} "
                   f"IND NAME:{self.holder_first.upper()} {self.holder_last.upper()}")
        else:
            ref = self.alnum(10)
            raw = f"{company} {purpose} WEB ID: {ref}"
        self.add(day=d, amount=amt, is_credit=credit, raw=raw, mode="ACH", ref=ref,
                 merchant=merchant, category=category, business=business)

    def high_value(self, payers: List[str], payees: List[str]) -> Tuple[bool, str, str, Decimal]:
        """(is_credit, counterparty, category, amount) for a wire or CHAPS payment."""
        r = self.r
        credit = r.random() < 0.45
        if r.random() < 0.35:
            name, cat = " ".join(self.person()), "Transfer"
        else:
            name, cat = (r.choice(payers), "Other_Income") if credit else (r.choice(payees), "Other")
        return credit, name, cat, money(math.exp(r.uniform(math.log(800), math.log(60000))))

    def us_wire(self):
        r = self.r
        credit, name, cat, amt = self.high_value(C.US_WIRE_PAYERS, C.US_WIRE_PAYEES)
        d, who, bank = self.day(), name.upper(), r.choice(C.US_WIRE_BANKS)
        s = self.wire_style
        if s == 0:
            ref = self.alnum(12)
            raw = f"WIRE TRANSFER {'CREDIT FROM' if credit else 'DEBIT TO'} {who} REF {ref}"
        elif s == 1:
            ref = self.digits(10) + "FF"
            raw = (f"FEDWIRE {'CREDIT' if credit else 'DEBIT'} VIA: {bank}/{self.digits(9)} {'B/O' if credit else 'A/C'}: {who} "
                   f"IMAD: {d.strftime('%m%d')}{self.alnum(8)}{self.digits(6)} TRN: {ref}")
        elif s == 2:
            ref = d.strftime("%y%m%d") + self.digits(6)
            raw = f"WT FED#{self.digits(5)} {bank} /{'ORG' if credit else 'BNF'}={who} SRF# {self.alnum(14)} TRN#{ref}"
        else:
            ref = self.digits(9)
            raw = f"{'Incoming' if credit else 'Outgoing'} {r.choice(['Domestic', 'International'])} Wire {name} {ref}"
        self.add(day=d, amount=amt, is_credit=credit, raw=raw, mode="WIRE", ref=ref, merchant=name, category=cat)
        if r.random() < 0.5:
            self.add(day=d, amount=money(r.choice([15, 18] if credit else [25, 30, 35, 45])), is_credit=False,
                     raw=f"{'INCOMING' if credit else 'OUTGOING'} WIRE {r.choice(['FEE', 'TRANSFER FEE'])}",
                     mode="OTHER", ref=None, merchant="", category="Bank_Fees")

    def build_us(self):
        r = self.r
        # income: biweekly or monthly payroll
        emp = r.choice(C.US_EMPLOYERS)
        emp_clean = emp.title().replace(" Llc", " LLC").replace(" Inc", " Inc")
        pay = money(r.uniform(1400, 4200))
        paydays = [r.randint(1, 3), r.randint(14, 17)] if r.random() < 0.6 else [r.randint(25, 28)]
        for p in paydays:
            self.us_ach(emp, r.choice(["PAYROLL", "DIR DEP", "DIRECT DEP"]), self.day(p, p), pay,
                        True, emp_clean, "Salary_Income")
        bills = C.US_ACH_BILLS
        housing = [m for m in bills if m.category == "Rent_Mortgage"]
        h = r.choice(housing)
        purpose = {"Rocket Mortgage": "MTG PYMT"}.get(h.name, "RENT PMT")
        self.us_ach(h.descriptor, purpose, self.day(1, 5), self.amount(h), False, h.name, h.category)
        others = [m for m in bills if m.category != "Rent_Mortgage"]
        for m in r.sample(others, r.randint(3, 6)):
            purpose = {"Utilities_Bills": "BILL PAY", "Insurance": "INS PREM",
                       "Loan_Repayment": "PAYMENT", "Tax_Government": "TAX PYMT"}[m.category]
            self.us_ach(m.descriptor, purpose, self.day(), self.amount(m), False, m.name,
                        m.category, m.business)
        for m in r.sample(C.US_SUBS, r.randint(2, 4)):
            self.us_card(m, self.day())
        for _ in range(r.randint(0, 3)):           # Zelle
            f, l = self.person()
            credit = r.random() < 0.45
            ref = "JPM99" + self.alnum(6) if r.random() < 0.5 else self.alnum(11)
            d = self.day()
            raw = (f"Zelle payment {'from' if credit else 'to'} {f} {l} {ref}" if r.random() < 0.6
                   else f"ZELLE {'FROM' if credit else 'TO'} {l.upper()} {f.upper()} ON {d.strftime('%m/%d')} REF # {ref}")
            self.add(day=d, amount=money(r.uniform(10, 600)), is_credit=credit, raw=raw,
                     mode="ZELLE", ref=ref, merchant=f"{f} {l}", category="Transfer")
        for _ in range(r.randint(0, 2)):           # ATM
            d = self.day()
            raw = f"ATM WITHDRAWAL {self.digits(6)} {d.strftime('%m%d')} {self.digits(3)} {r.choice(['MAIN ST', 'MARKET ST', '5TH AVE', 'OAK BLVD'])} {self.city} {self.state}"
            self.add(day=d, amount=Decimal(r.choice([20, 40, 60, 80, 100, 200])), is_credit=False,
                     raw=raw, mode="CASH", ref=None, merchant="", category="ATM_Cash")
        if r.random() < 0.5:                       # own-account transfer
            ref = self.digits(10)
            credit = r.random() < 0.4
            raw = (f"Online Transfer from SAV ...{self.digits(4)} transaction#: {ref}" if credit
                   else f"Online Transfer to SAV ...{self.digits(4)} transaction#: {ref}")
            self.add(day=self.day(), amount=money(r.uniform(50, 1500)), is_credit=credit, raw=raw,
                     mode="INTERNAL_TRANSFER", ref=ref, merchant="", category="Transfer")
        if r.random() < 0.35:                      # check
            n = str(r.randint(1001, 1450))
            self.add(day=self.day(), amount=money(r.uniform(25, 900)), is_credit=False,
                     raw=r.choice([f"CHECK {n}", f"CHECK # {n}", f"CHECK NO. {n}"]), mode="CHECK",
                     ref=n, merchant="", category="Other")
        # Wires are far rarer than this in real accounts; oversampled so the model sees enough.
        for _ in range(r.choice([0, 0, 0, 1, 1, 2])):
            self.us_wire()
        if r.random() < 0.4:                       # fee
            raw = r.choice(["MONTHLY SERVICE FEE", "OUT-OF-NETWORK ATM FEE", "OVERDRAFT FEE",
                            "FOREIGN TRANSACTION FEE", "PAPER STATEMENT FEE"])
            amt = {"MONTHLY SERVICE FEE": 12, "OVERDRAFT FEE": 34, "PAPER STATEMENT FEE": 3}.get(raw, r.choice([2.5, 3, 3.5]))
            self.add(day=self.end, amount=money(amt), is_credit=False, raw=raw, mode="OTHER",
                     ref=None, merchant="", category="Bank_Fees")
        if r.random() < 0.5:
            self.add(day=self.end, amount=money(r.uniform(0.05, 4.5)), is_credit=True,
                     raw=r.choice(["INTEREST PAYMENT", "INTEREST PAID"]), mode="OTHER", ref=None,
                     merchant="", category="Other_Income")
        if r.random() < 0.3:
            self.us_card(r.choice(C.US_CARD), self.day(), refund=True)

    # ---------------------------------------------------------------- UK lines
    def uk_card(self, m: C.Merchant, d: date, refund: bool = False):
        code = self.r.choice(["VIS", "VIS", ")))", "DEB"]) if not refund else "VIS"
        town = self.town if self.r.random() < 0.8 else self.r.choice(C.UK_TOWNS)
        store = self.digits(4) + " " if self.r.random() < 0.3 else ""
        if self.card_style in (0, 1):
            details = f"{m.descriptor} {store}{town}"
        else:
            details = f"CARD PAYMENT TO {m.descriptor} ON {(d - timedelta(days=self.r.randint(0, 2))).strftime('%d %b').upper()}"
        if refund:
            details += " REFUND"
        self.add(day=d, amount=self.amount(m), is_credit=refund, raw=f"{code} {details}",
                 mode="CARD", ref=None, merchant=m.name,
                 category="Other_Income" if refund else m.category,
                 business=m.business and not refund, type_code=code)

    def uk(self, code: str, details: str, d: date, amt: Decimal, credit: bool, mode: str,
           ref: Optional[str], merchant: str, category: str, business: bool = False):
        self.add(day=d, amount=amt, is_credit=credit, raw=f"{code} {details}", mode=mode, ref=ref,
                 merchant=merchant, category=category, business=business, type_code=code)

    def build_uk(self):
        r = self.r
        emp = r.choice(C.UK_EMPLOYERS)
        emp_clean = emp.title().replace(" Ltd", " Ltd").replace(" Plc", " plc").replace(" Nhs", " NHS")
        self.uk("BGC", f"{emp} {r.choice(['SALARY', 'PAYROLL', 'WAGES'])}", self.day(24, 28),
                money(r.uniform(1600, 4200)), True, "BACS", None, emp_clean, "Salary_Income")
        if r.random() < 0.55:                      # renter: standing order to landlord
            ll = r.choice(C.UK_LANDLORDS)
            ref = self.alnum(8)
            self.uk("SO", f"{ll} RENT {ref}", self.day(1, 3), money(r.uniform(650, 1900)), False,
                    "STANDING_ORDER", ref, ll.title().replace("Mgmt", "Management"), "Rent_Mortgage")
            bills = [m for m in C.UK_DD_BILLS if m.category != "Rent_Mortgage"]
        else:
            bills = C.UK_DD_BILLS
        mortgage = [m for m in bills if m.category == "Rent_Mortgage"]
        pool = [m for m in bills if m.category != "Rent_Mortgage"]
        picks = mortgage + r.sample(pool, r.randint(3, 6))
        for m in picks:
            ref = self.digits(r.choice([8, 10, 12]))
            self.uk("DD", f"{m.descriptor} {ref}", self.day(), self.amount(m), False,
                    "DIRECT_DEBIT", ref, m.name, m.category, m.business or m.category == "Tax_Government")
        for m in r.sample(C.UK_SUBS, r.randint(2, 4)):
            self.uk_card(m, self.day())
        for _ in range(r.randint(0, 3)):           # Faster Payments
            f, l = self.person()
            credit = r.random() < 0.45
            ref = self.alnum(r.choice([12, 16]))
            word = r.choice(["DINNER", "RENT SHARE", "THANKS", "BILLS", "HOLIDAY", "LOAN"])
            self.uk("FPI" if credit else "FPO", f"{f[0]} {l.upper()} {word} {ref}", self.day(),
                    money(r.uniform(10, 500)), credit, "FASTER_PAYMENT", ref, f"{f[0]} {l}", "Transfer")
            # label = what the line shows: an initial can't be expanded to a first name
        for _ in range(r.randint(0, 2)):           # ATM
            d = self.day()
            self.uk("ATM", f"CASH {r.choice(['NOTEMACHINE', 'LINK', 'SAINSBURYS BANK'])} {d.strftime('%d%b').upper()} @{r.randint(8, 22):02d}:{r.randint(0, 59):02d}",
                    d, Decimal(r.choice([10, 20, 30, 50, 100])), False, "CASH", None, "", "ATM_Cash")
        if r.random() < 0.5:
            ref = self.digits(8)
            credit = r.random() < 0.4
            self.uk("TFR", f"{'FROM' if credit else 'TO'} SAVINGS {self.digits(2)}-{self.digits(2)}-{self.digits(2)} {ref}",
                    self.day(), money(r.uniform(50, 1200)), credit, "INTERNAL_TRANSFER", ref, "", "Transfer")
        if r.random() < 0.15:
            n = self.digits(6)
            self.uk("CHQ", n, self.day(), money(r.uniform(20, 600)), False, "CHECK", n, "", "Other")
        for _ in range(r.choice([0, 0, 0, 1, 1, 2])):      # oversampled, like US wires
            credit, name, cat, amt = self.high_value(C.UK_CHAPS_PAYERS, C.UK_CHAPS_PAYEES)
            d, ref = self.day(), self.alnum(r.choice([8, 10, 16]))
            who = [name.upper(), f"{'FROM' if credit else 'TO'} {name.upper()}",
                   f"{name.upper()} REF", f"{'RECEIVED FROM' if credit else 'SENT TO'} {name.upper()} REF"][self.wire_style]
            self.uk(self.chaps_code, f"{who} {ref}", d, amt, credit, "CHAPS", ref, name, cat)
            if not credit and r.random() < 0.5:
                self.uk("CHG", r.choice(["CHAPS FEE", "CHAPS TRANSFER FEE"]), d, money(r.choice([15, 20, 25, 30])),
                        False, "OTHER", None, "", "Bank_Fees")
        if r.random() < 0.3:
            raw = r.choice(["NON-STERLING TRANSACTION FEE", "ARRANGED OVERDRAFT INTEREST", "MONTHLY ACCOUNT FEE"])
            self.uk("CHG", raw, self.end, money(r.choice([0.99, 2.75, 3, 5.5])), False, "OTHER", None, "", "Bank_Fees")
        if r.random() < 0.4:
            self.uk("INT", "INTEREST (GROSS)", self.end, money(r.uniform(0.05, 6)), True, "OTHER",
                    None, "", "Other_Income")
        if r.random() < 0.3:
            self.uk_card(r.choice(C.UK_CARD), self.day(), refund=True)

    def fill_card(self, n_target: int):
        pool = C.CATALOG[self.region]["card"]
        fn = self.us_card if self.region == "US" else self.uk_card
        while len(self.events) < n_target:
            fn(self.r.choice(pool), self.day())


def _post(events: List[Event], rng: random.Random, overdraft: bool = True) -> Tuple[Decimal, List[TransactionRow], List[str]]:
    """Put events in date order and run the balance through them."""
    # stable sort by date; within a day, credits first as many banks post them first
    evs = sorted(events, key=lambda e: (e.day, not e.is_credit, rng.random()))
    # Opening balance: random, but high enough that the month's lowest point
    # stays above zero, or dips into a small arranged overdraft (~30% of statements).
    run, lowest = Decimal(0), Decimal(0)
    for e in evs:
        run += e.amount if e.is_credit else -e.amount
        lowest = min(lowest, run)
    floor = -money(rng.uniform(20, 500)) if rng.random() < 0.3 and overdraft else money(rng.uniform(5, 400))
    opening = max(money(rng.uniform(300, 9000)), floor - lowest)
    bal = opening
    rows, codes = [], []
    for e in evs:
        bal = bal + e.amount if e.is_credit else bal - e.amount
        rows.append(TransactionRow(
            date=e.day.isoformat(), raw_narration=e.raw, clean_merchant=e.merchant,
            payment_mode=e.mode, reference_id=e.ref,
            debit=0.0 if e.is_credit else float(e.amount),
            credit=float(e.amount) if e.is_credit else 0.0,
            running_balance=float(bal), category=e.category,
            tax_deductible_flag=e.business or e.category == "Tax_Government",
        ))
        codes.append(e.type_code)
    return opening, rows, codes


def sample_statement(region: str, rng: random.Random, n_rows: Optional[int] = None) -> Statement:
    if region not in ("US", "UK"):
        raise ValueError(region)
    year, month = rng.choice([2024, 2025, 2026]), rng.randint(1, 12)
    start = date(year, month, 1)
    end = (date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1))
    g = _Gen(region, rng, start, end)
    g.build_us() if region == "US" else g.build_uk()
    g.fill_card(n_rows or rng.randint(18, 70))

    opening, rows, codes = _post(g.events, rng)
    if region == "US":
        addr = [f"{rng.randint(10, 9999)} {rng.choice(['Maple', 'Cedar', 'Lakeview', 'Hill'])} {rng.choice(['St', 'Ave', 'Dr'])}",
                f"{g.city.title()}, {g.state} {g.digits(5)}"]
        acct, sort = g.digits(rng.choice([10, 12])), ""
        currency = "USD"
    else:
        addr = [f"{rng.randint(1, 220)} {rng.choice(['Victoria', 'Church', 'Station', 'Park'])} {rng.choice(['Road', 'Street', 'Lane'])}",
                g.town.title(), f"{rng.choice(['LS', 'M', 'BS', 'NG', 'SE'])}{rng.randint(1, 28)} {rng.randint(1, 9)}{rng.choice('ABDEFGHJ')}{rng.choice('LNPQRSTUWX')}"]
        acct, sort = g.digits(8), f"{g.digits(2)}-{g.digits(2)}-{g.digits(2)}"
        currency = "GBP"
    return Statement(region=region, currency=currency, period_start=start, period_end=end,
                     opening=opening, rows=rows, type_codes=codes,
                     holder=f"{g.holder_first} {g.holder_last}", address=addr, account_no=acct,
                     sort_code=sort, meta={"card_style": g.card_style, "ach_style": g.ach_style})


def second_account(st: Statement, rng: random.Random) -> Statement:
    """A small second US account for the same person and month."""
    g = _Gen("US", rng, st.period_start, st.period_end)
    g.holder_first, g.holder_last = st.holder.split(" ", 1)
    savings = rng.random() < 0.6
    for _ in range(rng.randint(1, 7)):
        if savings:
            credit, ref = rng.random() < 0.65, g.digits(10)
            g.add(day=g.day(), amount=money(rng.uniform(25, 1500)), is_credit=credit,
                  raw=f"Online Transfer {'from' if credit else 'to'} CHK ...{st.account_no[-4:]} transaction#: {ref}",
                  mode="INTERNAL_TRANSFER", ref=ref, merchant="", category="Transfer")
        else:
            g.us_card(rng.choice(C.US_CARD), g.day())
    if savings:
        g.add(day=st.period_end, amount=money(rng.uniform(0.05, 30)), is_credit=True,
              raw=rng.choice(["INTEREST PAYMENT", "INTEREST PAID"]), mode="OTHER", ref=None,
              merchant="", category="Other_Income")
    else:
        emp = rng.choice(C.US_EMPLOYERS)
        g.us_ach(emp, "PAYROLL", g.day(), money(rng.uniform(300, 1800)), True,
                 emp.title().replace(" Llc", " LLC").replace(" Inc", " Inc"), "Salary_Income")
    opening, rows, codes = _post(g.events, rng, overdraft=not savings)
    return Statement(region="US", currency=st.currency, period_start=st.period_start, period_end=st.period_end,
                     opening=opening, rows=rows, type_codes=codes, holder=st.holder, address=st.address,
                     account_no=g.digits(len(st.account_no)), title="Savings" if savings else "Second Checking")
