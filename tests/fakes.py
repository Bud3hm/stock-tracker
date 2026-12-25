"""بدائل محلية لـ Supabase وYahoo لاختبار السلسلة كاملة دون شبكة أو أسرار."""

import copy
import re
from datetime import date

# PostgREST يعيد 1000 صف كحد أقصى للطلب الواحد افتراضيًا
POSTGREST_MAX_ROWS = 1000


class Response:
    def __init__(self, data):
        self.data = data


class Query:
    def __init__(self, db, table):
        self.db, self.table_name = db, table
        self.op, self.payload, self.conflict = "select", None, None
        self.columns, self.filters, self.orders = "*", [], []
        self.ignore = False
        self.window = None

    def select(self, columns="*"):
        self.columns = columns
        return self

    def insert(self, payload):
        self.op, self.payload = "insert", payload
        return self

    def update(self, payload):
        self.op, self.payload = "update", payload
        return self

    def upsert(self, payload, on_conflict=None, ignore_duplicates=False):
        self.op, self.payload, self.conflict = "upsert", payload, on_conflict
        self.ignore = ignore_duplicates
        return self

    def eq(self, column, value):
        self.filters.append(lambda row: row.get(column) == value)
        return self

    def in_(self, column, values):
        self.filters.append(lambda row: row.get(column) in values)
        return self

    def order(self, column, desc=False):
        self.orders.append((column, desc))
        return self

    def limit(self, count):
        self.window = (0, count - 1)
        return self

    def range(self, start, end):
        self.window = (start, end)
        return self

    def execute(self):
        if (self.op, self.table_name) in self.db.denied:
            raise PermissionError(f"permission denied for table {self.table_name}")

        rows = self.db.tables.setdefault(self.table_name, [])

        if self.op in ("insert", "upsert"):
            payload = self.payload if isinstance(self.payload, list) else [self.payload]
            keys = [k.strip() for k in (self.conflict or "").split(",") if k.strip()]
            index = {tuple(r.get(k) for k in keys): r for r in rows} if keys else {}
            seen = set()
            for record in payload:
                key = tuple(record.get(k) for k in keys)
                if keys and key in seen:
                    raise ValueError("ON CONFLICT cannot affect row a second time")
                seen.add(key)
                if keys and key in index and self.ignore:
                    continue
                if keys and key in index:
                    index[key].update(record)
                else:
                    rows.append(dict(record))
            return Response(payload)

        matched = [r for r in rows if all(f(r) for f in self.filters)]

        if self.op == "update":
            for row in matched:
                row.update(self.payload)
            return Response(matched)

        for column, desc in reversed(self.orders):
            matched.sort(key=lambda r: (r.get(column) is None, r.get(column)), reverse=desc)
        start, end = self.window or (0, len(matched))
        matched = matched[start:end + 1][:POSTGREST_MAX_ROWS]
        if self.columns != "*":
            names = [c.strip() for c in self.columns.split(",")]
            matched = [{n: r.get(n) for n in names} for r in matched]
        return Response(copy.deepcopy(matched))


class FakeSupabase:
    def __init__(self, stocks=()):
        self.tables = {"stocks": [dict(s) for s in stocks]}
        self.denied = set()

    def table(self, name):
        return Query(self, name)

    def metrics(self, stock_id, period_end):
        return {
            r["metric_name"]: r["metric_value"]
            for r in self.tables.get("financial_metrics", [])
            if r["stock_id"] == stock_id and r["period_end"] == period_end
        }


def stock(stock_id, symbol, model="standard", active=True):
    return {
        "id": stock_id, "symbol": symbol, "company_name": symbol, "sector": "x",
        "analysis_model": model, "priority": 1, "data_status": "ready",
        "is_active": active,
    }


def quarter_ends(count=8):
    """آخر الأرباع المكتملة نسبة لتاريخ اليوم، حتى لا تتقادم الاختبارات."""
    ends = {3: 31, 6: 30, 9: 30, 12: 31}
    today, out = date.today(), []
    year, month = today.year, (today.month - 1) // 3 * 3
    if month == 0:
        year, month = year - 1, 12
    for _ in range(count):
        out.append(f"{year}-{month:02d}-{ends[month]}")
        month -= 3
        if month == 0:
            year, month = year - 1, 12
    return out[::-1]


def company(revenue, growth=0.03, margin=0.15, ocf_ratio=1.1, equity=900.0, debt=300.0,
            quarters=None):
    """يبني {metric: {period: value}} ربعيًا بنمو ثابت."""
    data = {}
    for i, period in enumerate(quarters or quarter_ends()):
        rev = revenue * (1 + growth) ** i
        ni = rev * margin
        ocf = abs(ni) * ocf_ratio
        values = {
            "TotalRevenue": rev, "CostOfRevenue": rev * .6, "GrossProfit": rev * .4,
            "OperatingIncome": rev * (margin + .05), "PretaxIncome": ni * 1.1,
            "TaxProvision": abs(ni) * .1, "NetIncome": ni, "BasicEPS": ni / 100,
            "DilutedEPS": ni / 100, "TotalAssets": 2000 + 10 * i, "CurrentAssets": 800,
            "CashCashEquivalentsAndShortTermInvestments": 200 + i,
            "AccountsReceivable": rev * .2, "Inventory": rev * .2,
            "TotalLiabilitiesNetMinorityInterest": 2000 + 10 * i - equity,
            "CurrentLiabilities": 500, "TotalDebt": debt, "ShortTermDebt": debt / 3,
            "LongTermDebt": debt * 2 / 3, "StockholdersEquity": equity,
            "RetainedEarnings": 100, "OperatingCashFlow": ocf, "InvestingCashFlow": -10,
            "FinancingCashFlow": -5, "CapitalExpenditure": -abs(ni) * .2,
            "FreeCashFlow": ocf - abs(ni) * .2,
        }
        for name, value in values.items():
            data.setdefault("quarterly" + name, {})[period] = value
    return data


class HttpResponse:
    def __init__(self, payload, status=200):
        self.payload, self.status_code = payload, status
        self.text, self.content = "", b""

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self.payload


class FakeYahoo:
    """يحاكي fundamentals-timeseries وchart."""

    def __init__(self, companies=None, charts=None):
        self.companies, self.charts = companies or {}, charts or {}
        self.failing, self.status = set(), 500

    def get(self, url, **_):
        symbol = re.search(r"/([0-9]{4}\.SR)", url).group(1)
        if symbol in self.failing:
            return HttpResponse({}, self.status)
        if "/chart/" in url:
            return HttpResponse({"chart": {"result": [self.charts[symbol]]}})
        types = re.search(r"type=([^&]+)", url).group(1).split(",")
        result = []
        for name in types:
            points = self.companies[symbol].get(name)
            if points:
                result.append({
                    "meta": {"symbol": [symbol], "type": [name]},
                    "timestamp": [0] * len(points),
                    name: [
                        {"asOfDate": p, "periodType": "3M", "currencyCode": "SAR",
                         "reportedValue": {"raw": v}}
                        for p, v in points.items()
                    ],
                })
        return HttpResponse({"timeseries": {"result": result}})
