"""
يبني outlook_table.json ويختبره: كل نسبة تُحسب من تواريخ سابقة وتُقارن بما حدث.

python tools/measure_outlook.py DIR SCORES.json [--write]
DIR سجلات collect_universe، وSCORES ناتج measure_universe.py. لا يتصل بالقاعدة.
"""

import datetime
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests"), str(ROOT / "tools")]

from measure_score import entry_month, shift  # noqa: E402
from measure_universe import load  # noqa: E402
from outlook import (  # noqa: E402
    INPUTS, PRICE_HORIZONS, TABLE_FILE, pattern, score_band, shift_quarter, states)

PRIOR = 20              # يسحب العينات الصغيرة نحو النسبة العامة
MIN_TRAIN, MIN_GROUP = 300, 30
TAILS = {3: .25, 6: .25, 12: .25}


def observations(companies, scores):
    profit, price = {"1": [], "2": []}, {h: [] for h in PRICE_HORIZONS}
    for quarter in sorted(scores):
        label, entry = quarter[:7], entry_month(quarter)
        for symbol, score in scores[quarter].items():
            company = companies[symbol]
            found = states(company["data"], label)
            income = {p[:7]: v for p, v in company["data"].get(INPUTS[1], {}).items()}
            for ahead in profit if found else ():
                target = shift_quarter(label, int(ahead))
                before = shift_quarter(target, -4)
                if target in income and before in income:
                    profit[ahead].append((quarter, shift(target, 3), pattern(found),
                                          income[target] > income[before]))
            for months in PRICE_HORIZONS:
                end = shift(entry, months)
                closes = company["prices"]
                if entry in closes and end in closes:
                    price[months].append((quarter, end, company["model"], score,
                                          100 * (closes[end] / closes[entry] - 1)))
    return profit, price


def profit_table(rows):
    base, groups = statistics.mean(r[3] for r in rows), defaultdict(list)
    for row in rows:
        groups[row[2]].append(row[3])
    return base, {k: 100 * (sum(v) + PRIOR * base) / (len(v) + PRIOR)
                  for k, v in groups.items() if len(v) >= MIN_GROUP}


def score_limits(rows):
    return [round(x, 1) for x in statistics.quantiles([r[3] for r in rows], n=3)]


def price_table(rows, limits, tail):
    groups = defaultdict(list)
    for row in rows:
        groups[f"{row[2]}/{score_band(row[3], limits)}"].append(row[4])
    cuts = {k: statistics.quantiles(v, n=100) for k, v in groups.items() if len(v) >= MIN_GROUP}
    low = round(100 * tail)
    return {k: [round(c[low - 1], 1), round(c[49], 1), round(c[99 - low], 1)]
            for k, c in cuts.items()}


def walk(rows, fit):
    """(صفوف الاختبار، جدول من نتائج معروفة قبل تاريخ التوقع) لكل تاريخ."""

    for quarter in sorted({r[0] for r in rows}):
        known = [r for r in rows if r[1] <= entry_month(quarter)]
        if len(known) >= MIN_TRAIN:
            yield [r for r in rows if r[0] == quarter], fit(known)


def check_profit(rows):
    model = plain = dates = better = 0
    pairs = []
    for tests, (base, table) in walk(rows, profit_table):
        said = [table.get(r[2], 100 * base) for r in tests]
        errors = [((p / 100 - r[3]) ** 2, (base - r[3]) ** 2) for p, r in zip(said, tests)]
        a, b = (sum(e[i] for e in errors) for i in (0, 1))
        model, plain, dates, better = model + a, plain + b, dates + 1, better + (a < b)
        pairs += [(p, r[3]) for p, r in zip(said, tests)]
    calibration = []
    for low, high in ((0, 45), (45, 65), (65, 101)):
        inside = [p for p in pairs if low <= p[0] < high]
        if inside:
            calibration.append({"said": round(statistics.mean(p[0] for p in inside)),
                                "happened": round(100 * statistics.mean(p[1] for p in inside)),
                                "cases": len(inside)})
    return {"skill_percent": round(100 * (1 - model / plain), 1), "dates": dates,
            "dates_better": better, "calibration": calibration}


def check_price(rows, tail):
    def fit(known):
        limits = score_limits(known)
        return limits, price_table(known, limits, tail)
    below = above = total = dates = 0
    for tests, (limits, table) in walk(rows, fit):
        dates += 1
        for row in tests:
            cut = table.get(f"{row[2]}/{score_band(row[3], limits)}")
            if cut:
                total, below, above = total + 1, below + (row[4] < cut[0]), above + (row[4] > cut[2])
    return {"wanted_inside": round(100 - 200 * tail), "cases": total, "dates": dates,
            "inside": round(100 * (total - below - above) / total),
            "below": round(100 * below / total), "above": round(100 * above / total)}


def main(folder, scores_file, write):
    companies = load(folder)
    for company in companies.values():
        company["data"] = {name: {} for name in INPUTS}
        for metric, period, value in company["rows"]:
            if metric in INPUTS:
                company["data"][metric][period] = value
    scores = {q: v for q, v in json.loads(Path(scores_file).read_text()).items() if q >= "2021-12"}
    profit, price = observations(companies, scores)
    limits = score_limits(price[3])
    table = {
        "measured_at": datetime.date.today().isoformat(), "companies": len(companies),
        "from": min(scores), "to": max(scores), "score_limits": limits,
        "profit": {k: {p: round(v) for p, v in sorted(profit_table(rows)[1].items())}
                   for k, rows in profit.items()},
        "price": {str(h): price_table(rows, limits, TAILS[h]) for h, rows in price.items()},
        "check": {"profit": {k: check_profit(rows) for k, rows in profit.items()},
                  "price": {str(h): check_price(rows, TAILS[h]) for h, rows in price.items()}},
    }
    text = json.dumps(table, ensure_ascii=False, indent=1)
    if write:
        TABLE_FILE.write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], "--write" in sys.argv)
