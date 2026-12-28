"""
صواب الدرجة خارج عينة الضبط (docs/SCORE_VALIDATION_PLAN.md). لا يتصل بقاعدة الإنتاج.

python tools/measure_universe.py DIR [SCORES.json]
DIR: سجلات مهام collect_universe. يحتاج numpy محليًا (ليس من متطلبات التشغيل).
"""

import base64
import datetime
import json
import multiprocessing
import re
import statistics
import sys
import time
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests"), str(ROOT / "tools")]

import numpy as np  # noqa: E402

import measure_score as single  # noqa: E402
from fakes import stock  # noqa: E402

REAL_CLOCK = datetime.date, datetime.datetime
BATCH = 2
TOP_SHARE = 0.2
SAMPLES = 2000


def load(folder):
    found, traded = {}, {}
    for path in Path(folder).glob("*.log"):
        for line in path.open(encoding="utf-8"):
            match = re.search(r"@@CO (\S+) (\S+)", line)
            if match:
                found[match[1]] = json.loads(zlib.decompress(base64.b64decode(match[2])))
            match = re.search(r"@@CLOSE (\S+) (\S+) \S+ (\S+)", line)
            if match and float(match[3]):
                traded.setdefault(match[1], {})[match[2]] = float(match[3])
    for symbol, company in found.items():
        company["traded"] = {m: c for m, c in traded.get(symbol, {}).items() if m in company["prices"]}
    return {s: c for s, c in sorted(found.items()) if c["rows"] and c["prices"]}


def fresh_engines():
    """المحركات تربط الساعة والقاعدة عند الاستيراد، فتُستورد من جديد لكل ربع."""

    datetime.date, datetime.datetime = REAL_CLOCK
    for name, module in list(sys.modules.items()):
        path = getattr(module, "__file__", None) or ""
        if name not in ("measure_score", "fakes") and Path(path).parent == ROOT:
            del sys.modules[name]


def score_batch(job):
    companies, quarters = job
    stocks = [stock(i, s, c["model"]) for i, (s, c) in enumerate(companies, 1)]
    rows = [{"stock_id": i, "metric": metric, "period_end": period, "value": value,
             "period_type": "12M" if metric.startswith("annual") else "3M", "source": "x"}
            for i, (_, c) in enumerate(companies, 1) for metric, period, value in c["rows"]]
    output = {}
    for quarter in quarters:
        fresh_engines()
        try:
            output[quarter] = single.score_at((single.Router(None), stocks, rows, quarter))[1]
        except Exception:
            # شركة بلا بيانات توقف محركها: افصلها حتى لا تُسقط جارتها
            output[quarter] = {}
            if len(companies) > 1:
                for company in companies:
                    output[quarter].update(score_batch(([company], [quarter]))[quarter])
    datetime.date, datetime.datetime = REAL_CLOCK
    return output


def accuracy(groups, samples=SAMPLES, seed=7):
    """مثل confidence.pair_accuracy بحساب مصفوفي يناسب مئات الشركات."""

    names = sorted({name for group in groups for name in group})
    place, count = {name: i for i, name in enumerate(names)}, len(names)
    good, valid = [], []
    for group in groups:
        table = np.full((2, count), np.nan)
        for name, pair in group.items():
            table[:, place[name]] = pair
        score, gain = (np.nan_to_num(np.sign(row[:, None] - row)) for row in table)
        usable = (score != 0) & (gain != 0)
        good.append(((score == gain) & usable).astype(np.float32))
        valid.append(usable.astype(np.float32))

    draw, rates = np.random.default_rng(seed), []
    for _ in range(samples):
        weight = np.bincount(draw.integers(0, count, count), minlength=count).astype(np.float32)
        dates = draw.integers(0, len(groups), len(groups))
        rates.append(100 * sum(weight @ good[i] @ weight for i in dates)
                     / sum(weight @ valid[i] @ weight for i in dates))
    point = 100 * sum(g.sum() for g in good) / sum(v.sum() for v in valid)
    return [round(float(x), 1) for x in (point, *np.percentile(rates, (2.5, 97.5)))]


def top_share(groups):
    """أعلى 20% درجة مقابل متوسط العينة كل 3 أشهر، بعد التكلفة."""

    excess, value, sample, peak, worst = [], 1.0, 1.0, 1.0, 0.0
    for quarter in sorted(groups):
        pairs = sorted(groups[quarter].values())
        count = max(1, int(len(pairs) * TOP_SHARE))
        top = statistics.mean(g for _, g in pairs[-count:]) - single.ROUND_TRIP_COST
        everyone = statistics.mean(g for _, g in pairs)
        excess.append(top - everyone)
        value, sample = value * (1 + top / 100), sample * (1 + everyone / 100)
        peak = max(peak, value)
        worst = min(worst, 100 * (value / peak - 1))
    return {"periods": len(excess), "mean_excess_percent": round(statistics.mean(excess), 2),
            "periods_ahead": sum(x > 0 for x in excess),
            "total_percent": round(100 * (value - 1)),
            "sample_total_percent": round(100 * (sample - 1)),
            "max_drawdown_percent": round(worst, 1)}


def main(folder):
    companies = load(folder)
    today = datetime.date.today()
    prices = {s: c["prices"] for s, c in companies.items()}
    quarters = sorted({
        row[1] for c in companies.values() for row in c["rows"]
        if row[0].startswith("quarterly") and row[1][5:7] in ("03", "06", "09", "12")})
    quarters = [q for q in quarters if q >= "2021-12"
                and single.shift(single.entry_month(q), 3) < today.isoformat()[:7]]

    items = list(companies.items())
    jobs = [(items[i:i + BATCH], quarters) for i in range(0, len(items), BATCH)]
    scores, started = {q: {} for q in quarters}, time.time()
    with multiprocessing.get_context("spawn").Pool(4) as pool:
        for result in pool.imap_unordered(score_batch, jobs):
            for quarter, values in result.items():
                scores[quarter].update(values)
    print(f"{len(companies)} شركة، {len(quarters)} فترة، {time.time() - started:.0f} ثانية")

    if len(sys.argv) > 2:
        Path(sys.argv[2]).write_text(json.dumps(scores))    # مدخل measure_outlook.py

    horizons = {}
    for months in single.HORIZONS:
        groups = single.build_groups(scores, prices, months)
        point, low, high = accuracy(list(groups.values()))
        horizons[str(months)] = {"accuracy": point, "low": low, "high": high,
                                 "dates": len(groups), "from": min(groups), "to": max(groups)}
    print("@@EVIDENCE " + json.dumps({
        "measured_at": today.isoformat(), "metric": "decision_score",
        "sample": "out_of_sample", "companies": len(companies), "status": "experimental",
        "horizons": horizons,
        "top20_vs_sample_3m": top_share(single.build_groups(scores, prices, 3)),
        "limits": ["restated values", "estimated availability dates", "survivorship",
                   "6 and 12 month windows overlap", "benchmark is sample average, not TASI"],
    }, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1])
