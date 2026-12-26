"""
احتمال أن يزيد ربح الربع القادم عن الربع نفسه من السنة السابقة.

نموذج لوجستي مدرب على 204 شركات (profit_model.json، والقياس tools/measure_profit.py).
يُعلن التوقع "واثقًا" عند 75% فأكثر أو 25% فأقل، وما بينهما ترجيح لا أكثر.
"""

import json
import math
import statistics
from pathlib import Path

from closes import shift

MODEL_FILE = Path(__file__).with_name("profit_model.json")
SURE_UP, SURE_DOWN = 75, 25
FEATURES = (
    "income_change", "sales_change", "margin_change",
    "income_change_before", "sales_change_before", "margin_change_before",
    "income_vs_base", "average_vs_base", "season_vs_base",
    "good_quarters", "last_quarter", "loss_now", "loss_base", "return_6m")


def clip(value, low, high):
    return min(high, max(low, value))


def features(revenue, income, quarter_states, closes, label, month):
    """
    revenue وincome: {2026-09: قيمة}. label آخر ربع معلن، وmonth شهر التوقع.
    None إن نقص أحد آخر 6 أرباع. الأساس هو ربع السنة السابقة المقابل للربع القادم.
    """

    quarter = [shift(label, -3 * i) for i in range(6)]
    if any(q not in revenue or q not in income for q in quarter):
        return None
    last = [income[q] for q in quarter[:4]]
    scale = statistics.mean(abs(v) for v in last)
    base = income[quarter[3]]

    def against(value, other):
        return clip((value - other) / scale, -3, 3) if scale else 0.0

    found = []
    for now, before in ((quarter[0], quarter[4]), (quarter[1], quarter[5])):
        sales = revenue[now], revenue[before]
        found += [
            against(income[now], income[before]),
            clip(sales[0] / sales[1] - 1, -1, 1) if sales[1] > 0 else 0.0,
            clip(income[now] / sales[0] - income[before] / sales[1], -.5, .5)
            if min(sales) > 0 else 0.0]
    season = base - income[quarter[4]]
    found += [against(last[0], base), against(statistics.mean(last), base),
              against(last[0] + season, base)]
    found += [float(sum(quarter_states)), float(quarter_states[0])] if quarter_states else [0.0, 0.0]
    found += [float(last[0] < 0), float(base < 0)]
    earlier = shift(month, -6)
    found.append(clip(closes[month] / closes[earlier] - 1, -1, 2)
                 if closes.get(month) and closes.get(earlier) else 0.0)
    return found


def chance(model, values):
    """نسبة مئوية صحيحة، حتى يتفق المعروض مع حدود التصنيف."""

    total = model["weights"][0] + sum(
        w * (x - m) / d for w, x, m, d in zip(
            model["weights"][1:], values, model["mean"], model["spread"]))
    return round(100 / (1 + math.exp(-total)))


def is_sure(percent):
    return percent is not None and (percent >= SURE_UP or percent <= SURE_DOWN)


def load_model(path=MODEL_FILE):
    return json.loads(Path(path).read_text(encoding="utf-8"))
