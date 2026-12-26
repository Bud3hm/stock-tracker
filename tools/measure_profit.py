"""
يدرب profit_model.json ويختبره متقدمًا في الزمن (docs/SCORE_VALIDATION_PLAN.md).

python tools/measure_profit.py DIR SCORES.json [--write]
في كل تاريخ يُدرّب على نتائج أُعلنت قبله فقط. الملف المنشور مدرب على كل النتائج.
"""

import datetime
import json
import statistics
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests"), str(ROOT / "tools")]

import profit_model  # noqa: E402
from closes import known_month, shift  # noqa: E402
from measure_outlook import MIN_TRAIN  # noqa: E402
from measure_universe import load  # noqa: E402
from outlook import INPUTS, shift_quarter, states  # noqa: E402

RIDGE = 0.1                 # يعادل L2 = 1 في الخطة. ثُبت قبل الاختبار النهائي
FINAL_FROM = "2025-03"


def examples(companies, quarters):
    """[(ربع، شهر إعلان النتيجة، شركة، خصائص، النتيجة أو None)]"""

    rows = []
    for quarter in quarters:
        label = quarter[:7]
        for symbol, company in companies.items():
            sales, income = ({p[:7]: v for p, v in company["data"][n].items()} for n in INPUTS)
            values = profit_model.features(
                sales, income, states(company["data"], label), company["prices"],
                label, known_month(quarter))
            if values is None:
                continue
            target, base = shift_quarter(label, 1), shift_quarter(label, -3)
            truth = income[target] > income[base] if target in income else None
            rows.append((quarter, shift(target, 3), symbol, values, truth))
    return rows


def train(rows):
    inputs = np.array([r[3] for r in rows])
    truth = np.array([r[4] for r in rows], float)
    mean, spread = inputs.mean(0), inputs.std(0) + 1e-9
    matrix = np.c_[np.ones(len(rows)), (inputs - mean) / spread]
    penalty = RIDGE * len(rows) * np.eye(matrix.shape[1])
    penalty[0, 0] = 0
    weights = np.zeros(matrix.shape[1])
    for _ in range(30):
        guess = 1 / (1 + np.exp(-matrix @ weights))
        curve = guess * (1 - guess) + 1e-9
        weights -= np.linalg.solve(
            (matrix * curve[:, None]).T @ matrix + penalty,
            matrix.T @ (guess - truth) + penalty @ weights)
    return {"mean": mean.tolist(), "spread": spread.tolist(), "weights": weights.tolist()}


def walk(rows):
    """{(ربع، شركة): نسبة} بلا معلومة مستقبلية."""

    found = {}
    for quarter in sorted({r[0] for r in rows}):
        known = [r for r in rows if r[4] is not None and r[1] <= known_month(quarter)]
        if len(known) >= MIN_TRAIN:
            model = train(known)
            for row in rows:
                if row[0] == quarter:
                    found[quarter, row[2]] = profit_model.chance(model, row[3])
    return found


def check(rows, said, keep):
    pairs = [(r[0], said[r[0], r[2]], r[4]) for r in rows
             if r[4] is not None and (r[0], r[2]) in said and keep(r[0])]

    def right(chosen):
        return round(100 * statistics.mean((p > 50) == t for _, p, t in chosen), 1)

    sure = [p for p in pairs if profit_model.is_sure(p[1])]
    calibration = []
    for low, high in ((0, 25), (25, 45), (45, 65), (65, 75), (75, 101)):
        inside = [p for p in pairs if low <= p[1] < high]
        if inside:
            calibration.append({
                "said": round(statistics.mean(p[1] for p in inside)),
                "happened": round(100 * statistics.mean(p[2] for p in inside)),
                "cases": len(inside)})
    return {"cases": len(pairs), "dates": len({p[0] for p in pairs}), "right": right(pairs),
            "sure_cases": len(sure), "sure_right": right(sure),
            "worst_date": min(right([p for p in sure if p[0] == q]) for q in {p[0] for p in sure}),
            "calibration": calibration}


def prepare(folder):
    companies = load(folder)
    for company in companies.values():
        company["data"] = {name: {} for name in INPUTS}
        for metric, period, value in company["rows"]:
            if metric in INPUTS:
                company["data"][metric][period] = value
    return companies


def main(folder, scores_file, write):
    companies = prepare(folder)
    quarters = [q for q in sorted(json.loads(Path(scores_file).read_text())) if q >= "2021-12"]
    rows = examples(companies, quarters)
    said = walk(rows)
    table = {
        "measured_at": datetime.date.today().isoformat(), "companies": len(companies),
        "from": quarters[0], "to": quarters[-1], "features": list(profit_model.FEATURES),
        **train([r for r in rows if r[4] is not None]),
        "check": check(rows, said, lambda q: q >= FINAL_FROM),
        "development": check(rows, said, lambda q: q < FINAL_FROM)}
    text = json.dumps(table, ensure_ascii=False, indent=1)
    if write:
        profit_model.MODEL_FILE.write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], "--write" in sys.argv)
