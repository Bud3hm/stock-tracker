"""
المستشار: أربع إشارات متساوية ← نقاط من -4 إلى +4 ← مستوى قرار.

الدرجة، وتوقع الأرباح، واتجاه السعر، والسعر مقابل الربح. الأوزان لم تُضبط على النتائج.
النسب من advisor_table.json (204 شركات خارج العينة). توصية فقط: لا ينفذ أي صفقة.
صياغة القرار حسب وضع المالك في site/advice.js، حتى لا تغادر أرقام محفظته جهازه.
"""

import json
import os
import statistics
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

import outlook
from common import fetch_all, finish_run
from fair_value import trailing_sums

TABLE_FILE = Path(__file__).with_name("advisor_table.json")
CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{}?range=5y&interval=1mo"
SIGNALS = ("score", "profit", "trend", "price")
DETAILS = ("trend_gap", "price_gap", "trend_up", "trend_down")   # للتفسير فقط
NAMES = ["advisor_points"] + [f"advisor_{name}" for name in SIGNALS + DETAILS]
TREND_MONTHS, TREND_MIN, TREND_GAP = 10, 8, 0.03
CHEAP_MONTHS, CHEAP_MIN, CHEAP_GAP = 48, 18, 0.15
STALE_DAYS = 15


def shift(month, count):
    index = int(month[:4]) * 12 + int(month[5:7]) - 1 + count
    return f"{index // 12}-{index % 12 + 1:02d}"


def known_month(period_end):
    """أول شهر تكون فيه قوائم الربع معلنة: بعد شهرين، و3 للربع الرابع."""

    return shift(period_end[:7], 3 if period_end[5:7] == "12" else 2)


def side(value, gap):
    return (value > gap) - (value < -gap)


def recent_closes(closes, month):
    recent = [closes[m] for m in (shift(month, -i) for i in range(TREND_MONTHS)) if m in closes]
    return recent if month in closes and len(recent) >= TREND_MIN else None


def trend_gap(closes, month):
    recent = recent_closes(closes, month)
    return None if recent is None else closes[month] / statistics.mean(recent) - 1


def trend_signal(closes, month):
    gap = trend_gap(closes, month)
    return None if gap is None else side(gap, TREND_GAP)


def trend_price(closes, month, gap):
    """السعر الذي يصل به الشهر الحالي إلى هذا البعد عن المتوسط، وهو نفسه ضمن المتوسط."""

    recent = recent_closes(closes, month)
    if recent is None:
        return None
    return (1 + gap) * (sum(recent) - closes[month]) / (len(recent) - 1 - gap)


def earnings_multiple(closes, sums, month):
    """السعر ÷ ربح 12 شهرًا المعلن وقتها. سالب = خسارة، None = ناقص."""

    known = [p for p in sums if known_month(p) <= month]
    if not known or month not in closes:
        return None
    income = sums[max(known)]
    return closes[month] / income if income > 0 else -1.0


def price_gap(closes, sums, month):
    """بُعد مكرر الربح عن وسيط تاريخه. None = خسارة أو تاريخ قصير."""

    now = earnings_multiple(closes, sums, month)
    if now is None or now < 0:
        return None
    history = [v for v in (earnings_multiple(closes, sums, shift(month, -i))
                           for i in range(CHEAP_MONTHS)) if v and v > 0]
    if len(history) < CHEAP_MIN:
        return None
    return now / statistics.median(history) - 1


def price_signal(closes, sums, month):
    now = earnings_multiple(closes, sums, month)
    if now is not None and now < 0:
        return -1
    gap = price_gap(closes, sums, month)
    return None if gap is None else -side(gap, CHEAP_GAP)


def signals(score, limits, chance, closes, sums, month):
    """{إشارة: 1 أو 0 أو -1 أو None للناقص}"""

    return {
        "score": None if score is None else (score > limits[1]) - (score <= limits[0]),
        "profit": None if chance is None else (
            (chance >= outlook.OPTIMISTIC) - (chance < outlook.NEGATIVE)),
        "trend": trend_signal(closes, month),
        "price": price_signal(closes, sums, month),
    }


def points(found):
    """الناقص صفر، لكن لا قرار بلا درجة أو بلا اتجاه سعر."""

    if found["score"] is None or found["trend"] is None:
        return None
    return sum(value or 0 for value in found.values())


def level(total):
    return ("strong" if total >= 3 else "good" if total >= 1 else "neutral" if total == 0
            else "weak" if total >= -2 else "bad")


def load_table(path=TABLE_FILE):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def get_closes(symbol, today):
    """إغلاق شهري معدل بالتوزيعات، كما في القياس. الشهر الحالي هو آخر سعر."""

    for attempt in range(3):
        response = requests.get(
            CHART_URL.format(symbol), headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
        if response.status_code == 200:
            break
        time.sleep(2 * (attempt + 1))
    response.raise_for_status()
    result = response.json()["chart"]["result"][0]
    if result["meta"].get("symbol", symbol) != symbol:
        raise ValueError(f"Yahoo أعاد رمزًا آخر: {result['meta']['symbol']}")

    def day(stamp):
        return datetime.fromtimestamp(stamp + 3 * 3600, timezone.utc).date()

    if today - day(result["meta"]["regularMarketTime"]) > timedelta(days=STALE_DAYS):
        raise ValueError("آخر سعر قديم")
    closes = result["indicators"]["adjclose"][0]["adjclose"]
    return {day(s).isoformat()[:7]: c for s, c in zip(result["timestamp"], closes) if c}


def analyze(supabase, stock, limits, today):
    names = ["decision_score", "outlook_profit_1"]
    metrics = fetch_all(
        lambda: supabase.table("financial_metrics")
        .select("metric_name,metric_value,period_end").eq("stock_id", stock["id"])
        .in_("metric_name", names), ("period_end", "metric_name"))
    periods = [m["period_end"] for m in metrics if m["metric_name"] == "decision_score"]
    if not periods:
        return "skipped"
    period = max(periods)
    latest = {m["metric_name"]: float(m["metric_value"]) for m in metrics
              if m["period_end"] == period and m["metric_value"] is not None}
    income = {
        str(r["period_end"])[:10]: float(r["value"]) for r in fetch_all(
            lambda: supabase.table("financial_statements").select("metric,period_end,value")
            .eq("stock_id", stock["id"]).eq("metric", "quarterlyNetIncome"),
            ("period_end", "metric")) if r["value"] is not None}

    values, problem = dict.fromkeys(NAMES), None
    try:
        closes = get_closes(stock["symbol"], today)
        month, sums = max(closes), trailing_sums(income)
        found = signals(latest.get("decision_score"), limits, latest.get("outlook_profit_1"),
                        closes, sums, month)
        gaps = {"trend_gap": trend_gap(closes, month), "price_gap": price_gap(closes, sums, month)}
        values.update({f"advisor_{k}": None if v is None else 100 * v for k, v in gaps.items()},
                      advisor_trend_up=trend_price(closes, month, TREND_GAP),
                      advisor_trend_down=trend_price(closes, month, -TREND_GAP))
        values.update({f"advisor_{k}": v for k, v in found.items()},
                      advisor_points=points(found))
    except Exception as error:   # يُمسح القرار القديم ثم يُبلغ عن الخطأ
        problem = error
    now = datetime.now(timezone.utc).isoformat()
    supabase.table("financial_metrics").upsert(
        [{"stock_id": stock["id"], "metric_name": name, "period_end": period,
          "metric_value": None if value is None else float(value), "calculated_at": now}
         for name, value in values.items()],
        on_conflict="stock_id,metric_name,period_end").execute()
    if problem:
        raise problem
    total = values["advisor_points"]
    print(f"🧭 {stock['symbol']} | {'بلا قرار' if total is None else level(total)} | "
          f"النقاط={total} | {found}", flush=True)
    return "success"


def run_advisor():
    from supabase import create_client
    supabase = create_client(
        os.environ["SUPABASE_URL"],
        os.environ.get("SUPABASE_SECRET_KEY") or os.environ["SUPABASE_KEY"])
    stocks = (supabase.table("stocks").select("id,symbol")
              .eq("is_active", True).order("id").execute().data or [])
    limits, today, results = outlook.load_table()["score_limits"], datetime.now(timezone.utc).date(), []
    for stock in stocks:
        try:
            status = analyze(supabase, stock, limits, today)
        except Exception as error:
            print(f"🔴 {stock['symbol']}: {error}", flush=True)
            status = "error"
        results.append({"symbol": stock["symbol"], "status": status})
    finish_run("advisor", results)


if __name__ == "__main__":
    run_advisor()
