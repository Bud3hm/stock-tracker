"""
يبني advisor_table.json: ماذا حدث بعد كل مستوى قرار، وبعد كل ربح أو خسارة.

python tools/measure_advisor.py DIR SCORES.json [--write]
حدود الدرجة ونسب الأرباح في كل تاريخ من بيانات سابقة أو من التاريخ نفسه فقط.
"""

import datetime
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests"), str(ROOT / "tools")]

import advisor  # noqa: E402
from fair_value import trailing_sums  # noqa: E402
from measure_outlook import MIN_TRAIN, observations, profit_table  # noqa: E402
from measure_universe import load  # noqa: E402
from outlook import INPUTS, pattern, states  # noqa: E402

HORIZONS = (3, 6, 12)
MIN_DATE = 30
percent = lambda flags: round(100 * statistics.mean(flags))  # noqa: E731


class History:
    def __init__(self, companies, scores):
        self.companies, self.scores = companies, scores
        self.quarters = sorted(scores)
        self.sums = {s: trailing_sums(c["data"][INPUTS[1]]) for s, c in companies.items()}
        rows, self.fit, self.memo = observations(companies, scores)[0]["1"], {}, {}
        for quarter in self.quarters:
            values = sorted(scores[quarter].values())
            known = [r for r in rows if r[1] <= advisor.known_month(quarter)]
            self.fit[quarter] = (
                (values[len(values) // 3], values[2 * len(values) // 3]),
                profit_table(known)[1] if len(known) >= MIN_TRAIN else {})

    def price(self, symbol, month):
        return self.companies[symbol]["prices"].get(month)

    def points(self, symbol, month):
        if (symbol, month) not in self.memo:
            quarter = max((q for q in self.quarters if advisor.known_month(q) <= month), default=None)
            total = None
            if quarter and symbol in self.scores[quarter]:
                limits, table = self.fit[quarter]
                company = self.companies[symbol]
                found = states(company["data"], quarter[:7])
                total = advisor.points(advisor.signals(
                    self.scores[quarter][symbol], limits, table.get(pattern(found)) if found else None,
                    company["prices"], self.sums[symbol], month))
            self.memo[symbol, month] = total
        return self.memo[symbol, month]

    def decisions(self, months, keep=lambda model: True, least=MIN_DATE):
        """[(ربع، شركة، نقاط، عائد، تفوق على وسيط السوق)]"""

        rows = []
        for quarter in self.quarters:
            entry = advisor.known_month(quarter)
            end, group = advisor.shift(entry, months), []
            for symbol in self.scores[quarter]:
                total = self.points(symbol, entry)
                if total is not None and self.price(symbol, end):
                    group.append((symbol, total, 100 * (
                        self.price(symbol, end) / self.price(symbol, entry) - 1)))
            if len(group) >= least:
                middle = statistics.median(g[2] for g in group)
                rows += [(quarter, s, t, r, r > middle) for s, t, r in group
                         if keep(self.companies[s]["model"])]
        return rows

    def reached(self, target):
        """[(شركة، سعر الدخول، شهر الوصول، النقاط وقتها)] لأول وصول خلال سنة."""

        rows = []
        for quarter in self.quarters:
            entry = advisor.known_month(quarter)
            for symbol in self.scores[quarter]:
                start = self.price(symbol, entry)
                for count in range(1, 13) if start else ():
                    month = advisor.shift(entry, count)
                    now = self.price(symbol, month)
                    if now and (now / start - 1) * 100 * (1 if target > 0 else -1) >= abs(target):
                        rows.append((symbol, start, month, self.points(symbol, month)))
                        break
        return rows

    def after(self, rows, months):
        returns, high, low = [], [], []
        for symbol, start, month, _ in rows:
            path = [self.price(symbol, advisor.shift(month, i)) for i in range(1, months + 1)]
            if None not in path:
                returns.append(100 * (path[-1] / self.price(symbol, month) - 1))
                high.append(max(path) >= start)
                low.append(min(path) < start)
        return {"cases": len(returns), "up": percent(r > 0 for r in returns),
                "mean": round(statistics.mean(returns), 1),
                "back_to_entry": percent(high), "below_entry": percent(low)}


def gap(rows):
    good = [r[4] for r in rows if r[2] > 0]
    bad = [r[4] for r in rows if r[2] < 0]
    return 100 * (statistics.mean(good) - statistics.mean(bad)) if good and bad else None


def interval(rows, samples=2000):
    """إعادة معاينة بالشركة، ثم بكتل من 3 تواريخ متتالية. يُؤخذ الأوسع."""

    def ends(index, blocks):
        keys = sorted({r[index] for r in rows})
        place, table = {k: i for i, k in enumerate(keys)}, np.zeros((len(keys), 4))
        for row in rows:
            if row[2]:
                table[place[row[index]], (0 if row[2] > 0 else 2)] += row[4]
                table[place[row[index]], (1 if row[2] > 0 else 3)] += 1
        rng, found = np.random.default_rng(7), []
        for _ in range(samples):
            first = rng.integers(0, len(keys), -(-len(keys) // blocks))
            a = table[((first[:, None] + np.arange(blocks)) % len(keys)).ravel()].sum(0)
            found.append(100 * (a[0] / a[1] - a[2] / a[3]))
        return np.percentile(found, [2.5, 97.5])

    one, two = ends(1, 1), ends(0, 3)
    return round(float(min(one[0], two[0])), 1), round(float(max(one[1], two[1])), 1)


def main(folder, scores_file, write):
    companies = load(folder)
    for company in companies.values():
        company["data"] = {name: {} for name in INPUTS}
        for metric, period, value in company["rows"]:
            if metric in INPUTS:
                company["data"][metric][period] = value
    scores = {q: v for q, v in json.loads(Path(scores_file).read_text()).items() if q >= "2021-12"}
    history = History(companies, scores)

    levels, check = defaultdict(dict), {}
    for months in HORIZONS:
        rows = history.decisions(months)
        for name in ("strong", "good", "neutral", "weak", "bad"):
            inside = [r for r in rows if advisor.level(r[2]) == name]
            levels[name][str(months)] = {
                "beat": percent(r[4] for r in inside), "up": percent(r[3] > 0 for r in inside),
                "mean": round(statistics.mean(r[3] for r in inside), 1), "cases": len(inside)}
        dates = [gap([r for r in rows if r[0] == q]) for q in sorted({r[0] for r in rows})]
        dates = [d for d in dates if d is not None]
        low, high = interval(rows)
        check[str(months)] = {"gap": round(gap(rows), 1), "low": low, "high": high,
                              "dates": len(dates), "dates_better": sum(d > 0 for d in dates)}
    rows = history.decisions(6)
    by_model = {}
    for model in ("standard", "bank", "insurance"):
        inside = [r for r in rows if companies[r[1]]["model"] == model]
        value = gap(inside)
        by_model[model] = {"cases": len(inside), "gap": None if value is None else round(value, 1)}
        if value is not None:
            by_model[model]["low"], by_model[model]["high"] = interval(inside)

    gains = history.reached(10)
    table = {
        "measured_at": datetime.date.today().isoformat(), "companies": len(companies),
        "from": min(scores), "to": max(scores), "levels": levels, "check": check, "models": by_model,
        "gain_10": {name: {str(h): history.after([g for g in gains if g[3] is not None and keep(g[3])], h)
                           for h in (6, 12)}
                    for name, keep in (("good", lambda t: t > 0), ("bad", lambda t: t < 0))},
        "loss": {str(limit): {str(h): history.after(history.reached(-limit), h) for h in (6, 12)}
                 for limit in (10, 15, 20)},
    }
    text = json.dumps(table, ensure_ascii=False, indent=1)
    if write:
        advisor.TABLE_FILE.write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], "--write" in sys.argv)
