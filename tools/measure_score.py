"""
هل تفوقت الشركات الأعلى درجة لاحقًا؟ يعيد تشغيل المحركات عند كل ربع بما قبله فقط.

لا كتابة في قاعدة الإنتاج. الناتج score_evidence.json.
python tools/measure_score.py 1831.SR:standard 1150.SR:bank ...

القيود (تُكتب مع النتيجة): القيم كما هي اليوم لا كما أُعلنت أول مرة، تاريخ الإتاحة
تقديري متحفظ، الشركات الحالية فقط، والمحركات ضُبطت على الفترة نفسها.
"""

import contextlib
import datetime
import importlib
import io
import json
import multiprocessing
import os
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
os.environ.update(SUPABASE_URL="http://memory", SUPABASE_SECRET_KEY="memory")

import requests  # noqa: E402
import supabase  # noqa: E402

from confidence import pair_accuracy  # noqa: E402
from fakes import FakeSupabase, stock  # noqa: E402

CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{}?range=6y&interval=1mo"
HORIZONS = (3, 6, 12)
MIN_COMPANIES = 10
TOP = 5
# عمولة وانزلاق تقديريان للشراء والبيع معًا
ROUND_TRIP_COST = 0.5
STAGES = [
    ("financial_metrics", "run_metrics_pipeline"), ("bank_metrics", "run_bank_metrics"),
    ("insurance_metrics", "run_insurance_metrics"), ("scoring_engine", "run_scoring_engine"),
    ("signal_engine", "run_all_active_stocks"), ("bank_signal_engine", "run_all_active_banks"),
    ("insurance_signal_engine", "run_all_active_insurance"),
    ("turning_point_engine", "run_turning_point_engine"),
    ("data_quality_engine", "run_data_quality_engine"),
    ("decision_engine", "run_decision_engine"),
]


class Router:
    """المحركات تربط القاعدة عند الاستيراد، فنبدل القاعدة خلف نفس الكائن."""

    def __init__(self, db):
        self.db = db

    def table(self, name):
        return self.db.table(name)


def shift(month, count):
    year, number = int(month[:4]), int(month[5:7]) + count - 1
    return f"{year + number // 12}-{number % 12 + 1:02d}"


def entry_month(period_end):
    """نهاية الشهر الثاني بعد الربع، والثالث بعد السنة: بعد المهلة النظامية."""
    return shift(period_end[:7], 3 if period_end[5:7] == "12" else 2)


def adjusted_closes(symbol, this_month):
    response = requests.get(CHART.format(symbol), headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
    response.raise_for_status()
    result = response.json()["chart"]["result"][0]
    closes = result["indicators"]["adjclose"][0]["adjclose"]
    months = [time.strftime("%Y-%m", time.gmtime(s + 3 * 3600)) for s in result["timestamp"]]
    # الشهر الحالي غير مكتمل
    return {m: c for m, c in zip(months, closes) if c is not None and m < this_month}


def freeze_clock(month):
    """اليوم = نهاية شهر الدخول. وإلا اعتُبر الربع القديم متأخرًا وخُفضت درجته."""

    fixed = datetime.datetime(int(month[:4]), int(month[5:7]), 28, 12)

    class Date(datetime.date):
        @classmethod
        def today(cls):
            return cls(fixed.year, fixed.month, fixed.day)

    class DateTime(datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(*fixed.timetuple()[:5], tzinfo=tz)

        @classmethod
        def utcnow(cls):
            return cls(*fixed.timetuple()[:5])

    datetime.date, datetime.datetime = Date, DateTime


def score_at(job):
    """درجات ربع واحد، والمحركات لا ترى صفًا بعده."""

    router, stocks, rows, quarter = job
    supabase.create_client = lambda *_: router
    router.db = FakeSupabase(stocks)
    router.db.tables["financial_statements"] = [
        dict(r) for r in rows if str(r["period_end"]) <= quarter]
    freeze_clock(entry_month(quarter))
    with contextlib.redirect_stdout(io.StringIO()):
        for name, function in STAGES:
            try:
                getattr(importlib.import_module(name), function)()
            except SystemExit as stop:
                # يقتل العامل بصمت ويعلّق المجمع إلى الأبد
                raise RuntimeError(f"{name} توقف عند {quarter}") from stop
    symbols = {s["id"]: s["symbol"] for s in stocks}
    return quarter, {
        symbols[r["stock_id"]]: float(r["metric_value"])
        for r in router.db.tables["financial_metrics"]
        if r["metric_name"] == "decision_score" and r["period_end"] == quarter
        and r["metric_value"] is not None}


def replay(stocks, rows, quarters):
    """{ربع: {رمز: درجة}}، كل ربع في عملية مستقلة."""

    jobs = [(Router(None), stocks, rows, quarter) for quarter in quarters]
    # عملية جديدة لكل ربع: المحركات تربط القاعدة عند الاستيراد
    with multiprocessing.get_context("spawn").Pool(maxtasksperchild=1) as pool:
        return dict(pool.map(score_at, jobs, chunksize=1))


def build_groups(scores, prices, horizon):
    groups = {}
    for quarter, values in scores.items():
        start = entry_month(quarter)
        end = shift(start, horizon)
        group = {
            symbol: (score, 100 * (prices[symbol][end] / prices[symbol][start] - 1))
            for symbol, score in values.items()
            if start in prices.get(symbol, {}) and end in prices[symbol]}
        if len(group) >= MIN_COMPANIES:
            groups[quarter] = group
    return groups


def top_mean(pairs):
    """متوسط عائد أعلى الدرجات. المتساوون عند الحد يتقاسمون المقاعد،
    فالعائد لا يحسم من يدخل القائمة."""

    left, total = TOP, 0.0
    for score in sorted({s for s, _ in pairs}, reverse=True):
        gains = [gain for s, gain in pairs if s == score]
        seats = min(left, len(gains))
        total += seats * statistics.mean(gains)
        left -= seats
        if not left:
            break
    return total / TOP


def top_against_all(groups):
    """أعلى 5 درجات مقابل متوسط العينة، بعد التكلفة، كل 3 أشهر بلا تداخل."""

    excess, value, peak, worst = [], 1.0, 1.0, 0.0
    for quarter in sorted(groups):
        pairs = list(groups[quarter].values())
        everyone = statistics.mean(gain for _, gain in pairs)
        top = top_mean(pairs) - ROUND_TRIP_COST
        excess.append(top - everyone)
        value *= 1 + top / 100
        peak = max(peak, value)
        worst = min(worst, 100 * (value / peak - 1))
    return {"periods": len(excess), "mean_excess_percent": round(statistics.mean(excess), 2),
            "periods_ahead": sum(x > 0 for x in excess),
            "max_drawdown_percent": round(worst, 1)}


def summarize(scores, prices, today):
    horizons = {}
    for months in HORIZONS:
        groups = build_groups(scores, prices, months)
        if len(groups) < 4:
            continue
        point, low, high = pair_accuracy(list(groups.values()))
        horizons[str(months)] = {
            "accuracy": round(point, 1), "low": round(low, 1), "high": round(high, 1),
            "dates": len(groups), "from": min(groups), "to": max(groups)}
    return {
        "measured_at": today.isoformat(), "metric": "decision_score",
        "companies": len(prices), "status": "experimental", "horizons": horizons,
        "top5_vs_sample_3m": top_against_all(build_groups(scores, prices, 3)),
        "limits": ["restated values", "estimated availability dates",
                   "survivorship", "engines tuned on same period",
                   "benchmark is sample average, not TASI"],
    }


def main(arguments):
    stocks = [stock(i, *argument.split(":")) for i, argument in enumerate(arguments, 1)]
    router = Router(FakeSupabase(stocks))
    supabase.create_client = lambda *_: router

    import financial_data
    financial_data.run_financial_pipeline()
    rows = router.db.tables["financial_statements"]

    today = datetime.date.today()
    prices = {}
    for item in stocks:
        try:
            prices[item["symbol"]] = adjusted_closes(item["symbol"], today.isoformat()[:7])
        except Exception as error:
            print(f"::warning::{item['symbol']}: {error}")
        time.sleep(0.5)

    quarters = sorted({str(r["period_end"]) for r in rows if r["period_type"] == "3M"})
    quarters = [q for q in quarters if shift(entry_month(q), min(HORIZONS)) < today.isoformat()[:7]]
    result = summarize(replay(stocks, rows, quarters), prices, today)
    print("@@EVIDENCE " + json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1:])
