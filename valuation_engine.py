"""
التقييم السعري: المكررات، وموقعها من تاريخ الشركة، ونطاق القيمة التقديرية (fair_value.py).

للعرض فقط: لا يدخل في درجة القرار. يُحفظ في financial_metrics بأسماء valuation_*.
"""

import os
import statistics
import time
from datetime import date, datetime, timedelta, timezone

import requests
from supabase import create_client

from common import consecutive_tail, fetch_all, finish_run
from fair_value import REASONS, estimate

supabase = create_client(
    os.environ["SUPABASE_URL"],
    os.environ.get("SUPABASE_SECRET_KEY") or os.environ["SUPABASE_KEY"],
)

CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{}"
MIN_EPS = 0.10            # EPS بمنزلتين: تحت ذلك خطأ التقريب كبير
SHARES_TOLERANCE = 0.15   # أبعد من هذا: تغير رأس المال بعد آخر سنة
REPORT_DELAY = timedelta(days=60)
MIN_HISTORY = 24          # أشهر
STALE_DAYS = 15
SOURCE_ROUNDING = 0.02
# تُمسح إن لم يعد النطاق صالحًا، حتى لا يبقى نطاق قديم بجانب سعر جديد
FAIR_NAMES = (
    "valuation_fair_low", "valuation_fair_base", "valuation_fair_high",
    "valuation_method_gap", "valuation_sensitivity_rate", "valuation_sensitivity_growth",
)


def get_statements(stock_id):
    """{(سنوي/ربعي، البند): {تاريخ: قيمة}}"""

    rows = fetch_all(
        lambda: supabase.table("financial_statements")
        .select("metric,period_end,period_type,value")
        .eq("stock_id", stock_id),
        ("period_end", "metric", "period_type"),
    )
    data = {}
    for row in rows:
        if row["value"] is not None:
            data.setdefault(row["metric"], {})[row["period_end"][:10]] = float(row["value"])
    return data


def get_prices(symbol):
    """(آخر سعر، تاريخه، [(تاريخ، إغلاق شهري)])"""

    for attempt in range(3):
        response = requests.get(
            CHART_URL.format(symbol),
            params={"range": "5y", "interval": "1mo"},
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=20,
        )
        if response.status_code == 200:
            break
        time.sleep(2 * (attempt + 1))
    response.raise_for_status()

    result = response.json()["chart"]["result"][0]
    meta = result["meta"]
    if meta.get("symbol", symbol) != symbol:
        raise ValueError(f"Yahoo أعاد رمزًا آخر: {meta['symbol']}")

    def day(stamp):
        return datetime.fromtimestamp(stamp + 3 * 3600, timezone.utc).date()

    closes = [
        (day(stamp), close)
        for stamp, close in zip(
            result["timestamp"], result["indicators"]["quote"][0]["close"])
        if close
    ]
    return meta["regularMarketPrice"], day(meta["regularMarketTime"]), closes


def estimate_shares(data):
    """
    عدد الأسهم المنشور لآخر ربع. إن غاب أو خالف التقدير كثيرًا:
    الربح ÷ ربحية السهم (السنوي أدق، والأرباع تكشف تغير رأس المال).
    """

    def ratios(prefix, count):
        eps = data.get(f"{prefix}DilutedEPS", {})
        income = data.get(f"{prefix}NetIncome", {})
        return [
            income[p] / eps[p]
            for p in sorted(set(eps) & set(income))[-count:]
            if abs(eps[p]) >= MIN_EPS and income[p] / eps[p] > 0
        ]

    annual, quarters = ratios("annual", 1), ratios("quarterly", 3)
    recent = statistics.median(quarters) if len(quarters) >= 2 else None

    estimated = recent
    if annual and (recent is None or abs(recent / annual[0] - 1) <= SHARES_TOLERANCE):
        estimated = annual[0]

    published = data.get("quarterlySharesOutstanding", {})
    if published:
        latest = published[max(published)]
        if latest > 0 and (
            estimated is None or abs(latest / estimated - 1) <= SHARES_TOLERANCE
        ):
            return latest
    return estimated


def trailing_income(data, as_of):
    """ربح آخر 4 أرباع متتالية منتهية في as_of أو قبله، مع تاريخ آخرها."""

    income = data.get("quarterlyNetIncome", {})
    periods = [p for p in sorted(income) if p <= as_of.isoformat()][-4:]
    if len(periods) < 4 or len(consecutive_tail(periods)) < 4:
        return None, None
    return sum(income[p] for p in periods), periods[-1]


def calculate_valuation(data, price, closes, today):
    shares = estimate_shares(data)
    income, period = trailing_income(data, today)
    if shares is None or income is None:
        return None, None

    market_cap = price * shares
    equity = data.get("quarterlyStockholdersEquity", {}).get(period)
    values = {
        "valuation_price": price,
        "valuation_shares_estimate": shares,
        "valuation_market_cap": market_cap,
        "valuation_earnings_yield": income / market_cap * 100,
        # خسارة أو حقوق سالبة: المكرر بلا معنى، ولا يُعرض كرقم "رخيص"
        "valuation_pe": market_cap / income if income > 0 else None,
        "valuation_pb": market_cap / equity if equity and equity > 0 else None,
        "valuation_pe_percentile": None,
    }

    history = []
    for day, close in closes:
        past, _ = trailing_income(data, day - REPORT_DELAY)
        if past and past > 0:
            history.append(close * shares / past)
    if values["valuation_pe"] and len(history) >= MIN_HISTORY:
        values["valuation_pe_percentile"] = (
            sum(pe < values["valuation_pe"] for pe in history) / len(history) * 100)

    return values, period


def common_shareholders_view(data):
    """
    الحقوق والربح لحملة الأسهم العادية. الصكوك الدائمة تظهر ضمن الحقوق وتوزيعاتها
    لا تُخصم من الربح، فيبدو السهم أرخص مما هو (الإنماء: دفترية 12.8 لا 17.6).
    """
    equity = dict(data.get("quarterlyStockholdersEquity", {}))
    income = dict(data.get("quarterlyNetIncome", {}))
    shares = data.get("quarterlySharesOutstanding", {})

    for period, book in data.get("quarterlyBookValuePerShare", {}).items():
        if period in equity and period in shares:
            common = book * shares[period]
            if 0 < common < equity[period] * (1 - SOURCE_ROUNDING):
                equity[period] = common
    for period, paid in data.get("quarterlyPreferredDividends", {}).items():
        if period in income:
            income[period] -= abs(paid)
    return {**data, "quarterlyStockholdersEquity": equity, "quarterlyNetIncome": income}


def fair_range(data, model, closes, shares, period):
    """نطاق القيمة من مكررات الشركة نفسها ومن قيمتها الذاتية."""

    equity = data.get("quarterlyStockholdersEquity", {})
    pe_history, pb_history = [], []
    for day, close in closes:
        past, last = trailing_income(data, day - REPORT_DELAY)
        if past and past > 0:
            pe_history.append(close * shares / past)
        if last and equity.get(last, 0) > 0:
            pb_history.append(close * shares / equity[last])
    return estimate(data, model, shares, period, pe_history, pb_history)


def save_valuation(stock_id, period, values):
    # غياب valuation_pe مع عائد أرباح سالب يعني خسارة
    now = datetime.now(timezone.utc).isoformat()
    supabase.table("financial_metrics").upsert(
        [
            {
                "stock_id": stock_id,
                "calculated_at": now,
                "metric_name": name,
                "metric_value": value,
                "period_end": period,
            }
            for name, value in values.items()
            if value is not None or name in FAIR_NAMES
        ],
        on_conflict="stock_id,metric_name,period_end",
    ).execute()


def show(value, suffix=""):
    return "غير متاح" if value is None else f"{value:.1f}{suffix}"


def analyze(stock, today):
    symbol = stock["symbol"]
    price, price_day, closes = get_prices(symbol)
    if (today - price_day).days > STALE_DAYS:
        raise ValueError(f"آخر سعر قديم: {price_day}")

    data = common_shareholders_view(get_statements(stock["id"]))
    values, period = calculate_valuation(data, price, closes, today)
    if values is None:
        print(f"⚪ {symbol} | لا تكفي البيانات لحساب المكررات", flush=True)
        return "skipped"

    fair = fair_range(
        data, stock.get("analysis_model") or "standard", closes,
        values["valuation_shares_estimate"], period)
    values.update(fair.values or dict.fromkeys(FAIR_NAMES))
    values["valuation_fair_status"] = fair.status
    # رقم بصيغة 20261224: الجدول يقبل الأرقام فقط
    values["valuation_price_date"] = int(price_day.strftime("%Y%m%d"))

    save_valuation(stock["id"], period, values)
    print(
        f"💰 {symbol} | السعر={price:.2f} ({price_day}) | "
        f"مكرر الربح={show(values['valuation_pe'])} | "
        f"القيمة الدفترية={show(values['valuation_pb'])} | "
        f"أغلى من {show(values['valuation_pe_percentile'], '%')} من تاريخها | "
        f"أرباح حتى {period} | "
        + (f"نطاق القيمة={show(values['valuation_fair_low'])}–"
           f"{show(values['valuation_fair_high'])}" if fair.values
           else f"بلا نطاق: {REASONS[fair.status]}"),
        flush=True,
    )
    return "success"


def run_valuation_engine():
    stocks = (
        supabase.table("stocks").select("id,symbol,analysis_model")
        .eq("is_active", True).order("id").execute().data or []
    )
    today = date.today()
    results = []
    for stock in stocks:
        try:
            status = analyze(stock, today)
        except Exception as error:
            status = "error"
            print(f"🔴 {stock['symbol']} | {type(error).__name__}: {error}", flush=True)
        results.append({"symbol": stock["symbol"], "status": status})
        time.sleep(0.3)
    finish_run("valuation_engine", results)
    return results


if __name__ == "__main__":
    run_valuation_engine()
