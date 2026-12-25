"""
المصدر الثاني للقوائم المالية (StockAnalysis) + الأرقام الرسمية المدخلة يدويًا.

كل مصدر يعيد نفس الشكل، بأسماء بنود Yahoo حتى لا تتغير بقية المحركات:
    {(period_type, period_end, item): value}      item مثل "TotalRevenue"
"""

import csv
import re
import time
from calendar import monthrange
from html.parser import HTMLParser
from pathlib import Path

import requests

BASE_URL = "https://stockanalysis.com/quote/tadawul"
OFFICIAL_FILE = Path(__file__).resolve().parent / "official_statements.csv"
REQUEST_DELAY = 0.5

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

PAGES = {
    "income_statement": "financials/income-statement/",
    "balance_sheet": "financials/balance-sheet/",
    "cash_flow": "financials/cash-flow-statement/",
}

# الترتيب داخل كل بند = الأولوية: أول اسم موجود في الصفحة هو المستخدم.
PAGE_LABELS = {
    "income_statement": {
        "TotalRevenue": ["revenue", "total revenue"],
        "CostOfRevenue": ["cost of revenue"],
        "GrossProfit": ["gross profit"],
        "OperatingIncome": ["operating income"],
        "PretaxIncome": ["pretax income", "ebt including unusual items"],
        "TaxProvision": ["income tax expense", "income tax", "provision for income taxes"],
        "NetIncome": ["net income", "net income to common"],
        "BasicEPS": ["eps (basic)"],
        "DilutedEPS": ["eps (diluted)"],
        # بنوك
        "NetInterestIncome": ["net interest income"],
        "RevenueBeforeProvisions": ["revenues before loan losses"],
        "NonInterestExpense": ["total non-interest expense"],
        # تأمين
        "PremiumRevenue": ["premiums & annuity revenue"],
        "PolicyBenefits": ["policy benefits"],
        "PolicyAcquisitionCosts": ["policy acquisition & underwriting costs"],
        "SellingGeneralAdministrative": ["selling, general & administrative"],
    },
    "balance_sheet": {
        "TotalAssets": ["total assets"],
        "CurrentAssets": ["total current assets"],
        "CashCashEquivalentsAndShortTermInvestments": [
            "cash & short-term investments", "cash & cash equivalents",
            "cash & equivalents"],
        "AccountsReceivable": ["accounts receivable", "receivables"],
        "Inventory": ["inventory"],
        "TotalLiabilities": ["total liabilities"],
        "CurrentLiabilities": ["total current liabilities"],
        "TotalDebt": ["total debt"],
        "LongTermDebt": ["long-term debt"],
        "RetainedEarnings": ["retained earnings"],
        "TotalEquity": ["shareholders' equity", "total equity"],
        "MinorityInterest": ["minority interest"],
        "SharesOutstanding": ["total common shares outstanding"],
        "GrossLoans": ["gross loans"],
        "LoanLossAllowance": ["allowance for loan losses"],
        "TotalDeposits": ["total deposits"],
        "InsuranceLiabilities": ["insurance & annuity liabilities"],
    },
    # صافي الربح يتكرر في هذه الصفحة بتعريف مختلف، فلا يُقرأ منها
    "cash_flow": {
        "OperatingCashFlow": ["operating cash flow"],
        "InvestingCashFlow": ["investing cash flow"],
        "FinancingCashFlow": ["financing cash flow"],
        "TangibleCapex": ["capital expenditures"],
        "Intangibles": ["sale (purchase) of intangibles",
                        "purchase / sale of intangible assets"],
    },
}

PER_SHARE = {"BasicEPS", "DilutedEPS"}
MONTHS = {name: i for i, name in enumerate(
    "jan feb mar apr may jun jul aug sep oct nov dec".split(), start=1)}
UNITS = {"billions": 1e9, "millions": 1e6, "thousands": 1e3}


class TableParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables, self.cell = [], None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.tables.append([])
        elif tag == "tr" and self.tables:
            self.tables[-1].append([])
        elif tag in ("td", "th") and self.tables and self.tables[-1]:
            self.cell = []

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None:
            self.tables[-1][-1].append(" ".join(" ".join(self.cell).split()))
            self.cell = None


def normalize(text):
    return " ".join(str(text).replace("’", "'").split()).lower()


def parse_number(text):
    text = str(text).replace(",", "").replace("−", "-").strip()
    negative = text.startswith("(") and text.endswith(")")
    try:
        value = float(text.strip("()"))
    except ValueError:
        return None
    return -value if negative else value


def parse_period(text):
    """يقبل "Sep 30, 2026" و"Sep '26" و"Sep 2026"، ويعيد آخر يوم في الشهر."""
    text = normalize(text)
    names = "|".join(MONTHS)
    match = (
        re.search(rf"\b({names})[a-z]*\s+\d{{1,2}},\s*(\d{{4}})", text)
        or re.search(rf"\b({names})[a-z]*\s+'(\d{{2}})\b", text)
        or re.search(rf"\b({names})[a-z]*\s+(\d{{4}})\b", text)
    )
    if not match:
        return None
    month, year = MONTHS[match[1]], int(match[2])
    year += 2000 if year < 100 else 0
    return f"{year}-{month:02d}-{monthrange(year, month)[1]:02d}"


def parse_statement(html, period_type, page):
    """صفحة واحدة -> {(period_type, period_end, item): value}."""
    unit = re.search(r"\b(billions|millions|thousands)\s+(?:of\s+)?sar\b", normalize(html))
    if not unit:
        raise ValueError("وحدة الأرقام أو العملة غير معروفة في الصفحة")
    multiplier = UNITS[unit[1]]

    parser = TableParser()
    parser.feed(html)
    output = {}

    for table in parser.tables:
        rows = [row for row in table if row]
        header = next(
            (r for r in rows if normalize(r[0]).startswith("period ending")), None)
        if not header:
            continue

        # أعمدة TTM/Current تحمل تاريخ ربع لكنها ليست سنة ولا ربعًا
        skipped = {
            i for row in rows[:rows.index(header) + 1] for i, cell in enumerate(row)
            if re.search(r"\b(ttm|current)\b", normalize(cell)) and i
        }
        columns = {
            i: parse_period(cell) for i, cell in enumerate(header)
            if i and i not in skipped and parse_period(cell)
        }

        by_label = {}
        for row in rows:
            by_label.setdefault(normalize(row[0]), row)

        for item, labels in PAGE_LABELS[page].items():
            row = next((by_label[name] for name in labels if name in by_label), None)
            if row is None:
                continue
            for index, period_end in columns.items():
                value = parse_number(row[index]) if index < len(row) else None
                if value is not None:
                    scale = 1 if item in PER_SHARE else multiplier
                    output[(period_type, period_end, item)] = value * scale

    return to_yahoo_definitions(output)


def to_yahoo_definitions(values):
    """
    توحيد التعريف مع Yahoo:
    - حقوق المساهمين والمطلوبات بلا حقوق الأقلية.
    - الإنفاق الرأسمالي يشمل شراء الأصول غير الملموسة.
    """
    output = {}
    for (period_type, period_end, item), value in values.items():
        extra = lambda name: values.get((period_type, period_end, name), 0.0)
        if item == "TotalEquity":
            item, value = "StockholdersEquity", value - extra("MinorityInterest")
        elif item == "TotalLiabilities":
            item = "TotalLiabilitiesNetMinorityInterest"
        elif item == "TangibleCapex":
            item, value = "CapitalExpenditure", value + extra("Intangibles")
        elif item in ("MinorityInterest", "Intangibles"):
            continue
        output[(period_type, period_end, item)] = value
    return output


def fetch_page(symbol, page, period_type):
    url = f"{BASE_URL}/{symbol.split('.')[0]}/{PAGES[page]}"
    if period_type == "3M":
        url += "?p=quarterly"
    response = requests.get(url, headers=HEADERS, timeout=25)
    response.raise_for_status()
    return response.text


def fetch_stockanalysis(symbol):
    """يعيد (values, errors). تعطل صفحة لا يوقف بقية الصفحات."""
    values, errors = {}, []
    for period_type in ("12M", "3M"):
        for page in PAGES:
            try:
                parsed = parse_statement(
                    fetch_page(symbol, page, period_type), period_type, page)
                if not parsed:
                    raise ValueError("لم يُقرأ أي بند من الصفحة")
                values.update(parsed)
            except Exception as error:
                errors.append(f"{page}/{period_type}: {type(error).__name__}: {error}")
            time.sleep(REQUEST_DELAY)
    return values, errors


def load_official(symbol, path=OFFICIAL_FILE):
    """أرقام من إفصاحات تداول. كل صف يحتاج رابط الإفصاح، والقيمة بالريال كاملًا."""
    values = {}
    if not Path(path).exists():
        return values
    with open(path, encoding="utf-8-sig", newline="") as handle:
        for line, row in enumerate(csv.DictReader(handle), start=2):
            if row["symbol"] != symbol:
                continue
            if row["period_type"] not in ("3M", "12M") or not row["url"].startswith("http"):
                raise ValueError(f"{Path(path).name}:{line}: period_type أو url غير صالح")
            values[(row["period_type"], row["period_end"], row["item"])] = float(row["value"])
    return values
