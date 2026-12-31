"""Merchant and counterparty catalog for the synthetic statement generator.

Each entry knows its clean name and category, so every generated row has an
exact label. Descriptor formats are modelled on real US/UK statement lines
(see DoDataThings README formats and UK payment-type codes); the merchants are
real brands because real statements name real brands. People, employers'
payroll references and the issuing banks are fictional.

Row format: (clean_name, descriptor, category, min_amount, max_amount, business)
  descriptor  how the name prints on a statement (often truncated / upper-case)
  business    True if a bookkeeper would usually treat it as a business expense
"""
from typing import Dict, List, NamedTuple


class Merchant(NamedTuple):
    name: str
    descriptor: str
    category: str
    lo: float
    hi: float
    business: bool = False


def _m(rows) -> List[Merchant]:
    return [Merchant(*r) for r in rows]


# ---------------------------------------------------------------- US card spend
US_CARD = _m([
    ("Whole Foods Market", "WHOLEFDS", "Groceries", 18, 220),
    ("Trader Joe's", "TRADER JOE S", "Groceries", 12, 140),
    ("Safeway", "SAFEWAY", "Groceries", 10, 180),
    ("Kroger", "KROGER", "Groceries", 10, 200),
    ("H-E-B", "H-E-B", "Groceries", 15, 190),
    ("Costco", "COSTCO WHSE", "Groceries", 40, 420),
    ("Aldi", "ALDI", "Groceries", 12, 110),
    ("Starbucks", "STARBUCKS STORE", "Food_Dining", 4, 18),
    ("Chipotle", "CHIPOTLE", "Food_Dining", 9, 32),
    ("McDonald's", "MCDONALD'S F", "Food_Dining", 5, 24),
    ("Chick-fil-A", "CHICK-FIL-A", "Food_Dining", 7, 30),
    ("Panera Bread", "PANERA BREAD", "Food_Dining", 8, 35),
    ("DoorDash", "DOORDASH", "Food_Dining", 15, 70),
    ("Uber Eats", "UBER *EATS", "Food_Dining", 14, 65),
    ("Blue Bottle Coffee", "BLUE BOTTLE COFFEE", "Food_Dining", 5, 16),
    ("Amazon", "AMAZON MKTPL", "Shopping_Retail", 8, 260),
    ("Target", "TARGET", "Shopping_Retail", 10, 240),
    ("Walmart", "WAL-MART", "Shopping_Retail", 8, 230),
    ("Best Buy", "BESTBUY", "Shopping_Retail", 20, 900),
    ("Home Depot", "THE HOME DEPOT", "Shopping_Retail", 15, 480),
    ("Lowe's", "LOWES", "Shopping_Retail", 15, 420),
    ("TJ Maxx", "TJMAXX", "Shopping_Retail", 15, 160),
    ("Shell", "SHELL OIL", "Transport", 25, 85),
    ("Chevron", "CHEVRON", "Transport", 25, 90),
    ("Exxon", "EXXONMOBIL", "Transport", 25, 85),
    ("Uber", "UBER *TRIP", "Transport", 8, 60),
    ("Lyft", "LYFT *RIDE", "Transport", 8, 55),
    ("ChargePoint", "CHARGEPOINT", "Transport", 6, 40),
    ("Delta Air Lines", "DELTA AIR", "Travel", 120, 780),
    ("United Airlines", "UNITED", "Travel", 110, 720),
    ("Marriott", "MARRIOTT", "Travel", 130, 640),
    ("Airbnb", "AIRBNB", "Travel", 90, 900),
    ("Expedia", "EXPEDIA", "Travel", 80, 850),
    ("CVS Pharmacy", "CVS/PHARMACY", "Healthcare_Medical", 6, 90),
    ("Walgreens", "WALGREENS", "Healthcare_Medical", 6, 80),
    ("AMC Theatres", "AMC", "Entertainment", 12, 60),
    ("Ticketmaster", "TICKETMASTER", "Entertainment", 40, 380),
    ("Steam", "STEAMGAMES.COM", "Entertainment", 5, 70),
    ("Great Clips", "GREAT CLIPS", "Personal_Care", 18, 40),
    ("Sephora", "SEPHORA", "Personal_Care", 15, 160),
    ("Planet Fitness", "PLANET FITNESS", "Personal_Care", 10, 25),
    ("Coursera", "COURSERA", "Education", 39, 79),
    ("Barnes & Noble", "BARNES & NOBLE", "Education", 10, 90),
])

# Recurring online charges, billed to a card.
US_SUBS = _m([
    ("Netflix", "NETFLIX.COM", "Subscriptions", 7.99, 22.99),
    ("Spotify", "SPOTIFY USA", "Subscriptions", 11.99, 19.99),
    ("Apple", "APPLE.COM/BILL", "Subscriptions", 0.99, 19.99),
    ("Google", "GOOGLE *GSUITE", "Subscriptions", 6, 18, True),
    ("Adobe", "ADOBE *CREATIVE CLD", "Subscriptions", 22.99, 59.99, True),
    ("Microsoft", "MSFT *MICROSOFT 365", "Subscriptions", 9.99, 12.99, True),
    ("Dropbox", "DROPBOX", "Subscriptions", 11.99, 19.99, True),
    ("Amazon Web Services", "AWS EMEA", "Subscriptions", 3, 180, True),
    ("OpenAI", "OPENAI *CHATGPT SUBSCR", "Subscriptions", 20, 20, True),
])

# Billers that pull by ACH (shows "PPD ID" / "WEB ID").
US_ACH_BILLS = _m([
    ("PG&E", "PGANDE WEB ONLINE", "Utilities_Bills", 60, 260),
    ("Duke Energy", "DUKE ENERGY", "Utilities_Bills", 70, 240),
    ("Con Edison", "CON ED OF NY", "Utilities_Bills", 60, 230),
    ("Comcast", "COMCAST", "Utilities_Bills", 55, 140),
    ("Verizon", "VERIZON WIRELESS", "Utilities_Bills", 45, 160),
    ("AT&T", "ATT", "Utilities_Bills", 45, 150),
    ("T-Mobile", "T-MOBILE", "Utilities_Bills", 40, 140),
    ("State Farm", "STATE FARM RO 27", "Insurance", 80, 260),
    ("GEICO", "GEICO", "Insurance", 70, 230),
    ("Progressive", "PROGRESSIVE INS", "Insurance", 70, 240),
    ("Rocket Mortgage", "ROCKET MORTGAGE", "Rent_Mortgage", 1200, 3400),
    ("Greystar", "GREYSTAR", "Rent_Mortgage", 1100, 3200),
    ("Equity Residential", "EQUITY RESIDENTIAL", "Rent_Mortgage", 1300, 3500),
    ("Discover", "DISCOVER E-PAYMENT", "Loan_Repayment", 50, 1500),
    ("Capital One", "CAPITAL ONE CRCARDPMT", "Loan_Repayment", 50, 1500),
    ("American Express", "AMEX EPAYMENT", "Loan_Repayment", 80, 2500),
    ("Navient", "NAVIENT", "Loan_Repayment", 120, 450),
    ("Toyota Financial", "TOYOTA MOTOR CR", "Loan_Repayment", 280, 620),
    ("IRS", "IRS USATAXPYMT", "Tax_Government", 150, 3000, True),
    ("Franchise Tax Board", "FRANCHISE TAX BD", "Tax_Government", 80, 1200, True),
])

US_EMPLOYERS = ["NORTHWIND TRADERS", "BLUE HERON LOGISTICS", "CEDAR VALLEY HEALTH",
                "ORBITAL DYNAMICS INC", "PINE STREET SCHOOLS", "LUMEN ANALYTICS LLC"]

# ---------------------------------------------------------------- UK card spend
UK_CARD = _m([
    ("Tesco", "TESCO STORES", "Groceries", 6, 140),
    ("Sainsbury's", "SAINSBURYS S/MKTS", "Groceries", 6, 130),
    ("Asda", "ASDA SUPERSTORE", "Groceries", 8, 150),
    ("Aldi", "ALDI", "Groceries", 8, 90),
    ("Lidl", "LIDL GB", "Groceries", 6, 80),
    ("Waitrose", "WAITROSE", "Groceries", 8, 120),
    ("Co-op", "CO-OP GROUP FOOD", "Groceries", 3, 40),
    ("Marks & Spencer", "M&S SIMPLY FOOD", "Groceries", 4, 60),
    ("Greggs", "GREGGS", "Food_Dining", 2, 12),
    ("Pret A Manger", "PRET A MANGER", "Food_Dining", 3, 15),
    ("Costa Coffee", "COSTA COFFEE", "Food_Dining", 3, 12),
    ("Nando's", "NANDOS", "Food_Dining", 12, 55),
    ("Deliveroo", "DELIVEROO", "Food_Dining", 14, 50),
    ("Just Eat", "JUST EAT.CO.UK LTD", "Food_Dining", 12, 45),
    ("Wetherspoon", "JD WETHERSPOON", "Food_Dining", 6, 40),
    ("Amazon", "AMAZON.CO.UK", "Shopping_Retail", 5, 220),
    ("Argos", "ARGOS LTD", "Shopping_Retail", 10, 260),
    ("Boots", "BOOTS", "Healthcare_Medical", 3, 60),
    ("Primark", "PRIMARK", "Shopping_Retail", 5, 80),
    ("John Lewis", "JOHN LEWIS", "Shopping_Retail", 15, 400),
    ("Currys", "CURRYS", "Shopping_Retail", 20, 700),
    ("B&Q", "B & Q", "Shopping_Retail", 10, 260),
    ("TfL", "TFL TRAVEL CH", "Transport", 2.8, 22),
    ("Trainline", "TRAINLINE.COM", "Transport", 12, 180),
    ("Shell", "SHELL", "Transport", 30, 95),
    ("BP", "BP", "Transport", 30, 95),
    ("Uber", "UBER *TRIP", "Transport", 7, 40),
    ("easyJet", "EASYJET", "Travel", 35, 320),
    ("British Airways", "BRITISH A", "Travel", 90, 900),
    ("Premier Inn", "PREMIER INN", "Travel", 55, 240),
    ("Odeon", "ODEON CINEMAS", "Entertainment", 8, 40),
    ("PureGym", "PUREGYM", "Personal_Care", 20, 35),
    ("Superdrug", "SUPERDRUG", "Personal_Care", 3, 40),
    ("Waterstones", "WATERSTONES", "Education", 6, 50),
])

UK_SUBS = _m([
    ("Netflix", "NETFLIX.COM", "Subscriptions", 5.99, 17.99),
    ("Spotify", "SPOTIFY", "Subscriptions", 11.99, 19.99),
    ("Disney+", "DISNEY PLUS", "Subscriptions", 4.99, 12.99),
    ("Amazon Prime", "AMAZON PRIME*", "Subscriptions", 8.99, 8.99),
    ("Apple", "APPLE.COM/BILL", "Subscriptions", 0.99, 14.99),
    ("Microsoft", "MICROSOFT*365", "Subscriptions", 5.99, 10.99, True),
    ("Xero", "XERO UK", "Subscriptions", 15, 47, True),
])

# Direct-debit billers (print as "DD <name>").
UK_DD_BILLS = _m([
    ("British Gas", "BRITISH GAS", "Utilities_Bills", 45, 220),
    ("Octopus Energy", "OCTOPUS ENERGY", "Utilities_Bills", 40, 210),
    ("EDF Energy", "EDF ENERGY", "Utilities_Bills", 40, 200),
    ("Thames Water", "THAMES WATER", "Utilities_Bills", 25, 60),
    ("BT", "BT GROUP PLC", "Utilities_Bills", 30, 75),
    ("Virgin Media", "VIRGIN MEDIA", "Utilities_Bills", 30, 90),
    ("Vodafone", "VODAFONE LTD", "Utilities_Bills", 12, 60),
    ("EE", "EE LIMITED", "Utilities_Bills", 12, 60),
    ("Aviva", "AVIVA", "Insurance", 15, 90),
    ("Direct Line", "DIRECT LINE INS", "Insurance", 20, 110),
    ("Admiral", "ADMIRAL INSURANCE", "Insurance", 25, 120),
    ("Nationwide Mortgage", "NATIONWIDE B S", "Rent_Mortgage", 650, 2100),
    ("Barclaycard", "BARCLAYCARD", "Loan_Repayment", 40, 900),
    ("Student Loans Company", "SLC RECEIPTS", "Loan_Repayment", 20, 260),
    ("TV Licensing", "TV LICENCE MBP", "Tax_Government", 14.5, 14.5),
    ("Lambeth Council", "LB LAMBETH C TAX", "Tax_Government", 95, 240),
    ("Leeds City Council", "LEEDS CITY COUNCIL", "Tax_Government", 90, 230),
    ("HMRC", "HMRC GOV.UK SA", "Tax_Government", 150, 2500, True),
])

UK_LANDLORDS = ["HARBOUR LETTINGS", "OAKWOOD PROPERTY MGMT", "R PATEL", "GREENSIDE ESTATES"]
UK_EMPLOYERS = ["NORTHWIND TRADERS LTD", "KESTREL DIGITAL LTD", "ASHFORD NHS TRUST",
                "MERIDIAN RETAIL PLC", "BRIGHTWATER COUNCIL", "HALCYON STUDIO LTD"]

# Fictional people for person-to-person payments.
FIRST = ["James", "Maria", "Priya", "Daniel", "Aisha", "Tom", "Chloe", "Wei", "Olivia",
         "Mohammed", "Grace", "Lucas", "Sofia", "Ethan", "Hannah", "Kwame", "Emily", "Ravi"]
LAST = ["Carter", "Nguyen", "Okafor", "Hughes", "Patel", "Murphy", "Rossi", "Kim", "Evans",
        "Shah", "Bennett", "Lopez", "Walsh", "Chen", "Brooks", "Mensah", "Taylor", "Ali"]

US_CITIES = [("SAN FRANCISCO", "CA"), ("OAKLAND", "CA"), ("AUSTIN", "TX"), ("HOUSTON", "TX"),
             ("SEATTLE", "WA"), ("DENVER", "CO"), ("CHICAGO", "IL"), ("BROOKLYN", "NY"),
             ("ATLANTA", "GA"), ("BOSTON", "MA"), ("PHOENIX", "AZ"), ("MIAMI", "FL")]
UK_TOWNS = ["LONDON", "MANCHESTER", "LEEDS", "BRISTOL", "BIRMINGHAM", "GLASGOW", "CARDIFF",
            "NOTTINGHAM", "SHEFFIELD", "EDINBURGH", "BRIGHTON", "YORK"]

CATALOG: Dict[str, Dict[str, List[Merchant]]] = {
    "US": {"card": US_CARD, "subs": US_SUBS, "bills": US_ACH_BILLS},
    "UK": {"card": UK_CARD, "subs": UK_SUBS, "bills": UK_DD_BILLS},
}

# ------------------------------------------- high-value payments (WIRE, CHAPS)
# Fictional firms. Printed in upper case; these are the clean names.
US_WIRE_PAYEES = ["Clearwater Title Company", "Summit Escrow Services", "Lakeside Settlement Group",
                  "Brightline Auto Imports", "Hollis & Grant Attorneys", "Cedar Ridge Builders"]
US_WIRE_PAYERS = ["Tidewater Consulting Group", "Blue Mesa Partners", "Orchard Lane Holdings",
                  "Keystone Estate Services", "Larkspur Capital", "Granite Peak Advisors"]
US_WIRE_BANKS = ["FIRST PLAINS BANK", "PRAIRIE VALLEY TRUST", "COASTAL NATIONAL BANK", "MIDLAND STATE BANK"]
UK_CHAPS_PAYEES = ["Hargreaves Solicitors", "Penrose & Vale Conveyancing", "Ashdown Legal",
                   "Fairfield Property Lawyers", "Kingsmead Car Sales", "Whitmore Building Contractors"]
UK_CHAPS_PAYERS = ["Marlow & Finch Solicitors", "Stonebridge Conveyancing", "Eastgate Probate Services",
                   "Thornbury Investments", "Redcliffe Consulting", "Hartwell Estates"]
