"""
التوقع بالأرقام: احتمال تحسن الربح لربعين، وثلاثة سيناريوهات للسعر.

الربع القادم من profit_model.py، وما بعده والسعر تكرار مقاس في outlook_table.json.
كلها مقاسة على 204 شركات خارج العينة، لا تقدير.
للعرض فقط: لا يغير الدرجة، وليس توصية. القاعدة في .claude/rules/investment-analysis.md
"""

import json
import os
from datetime import datetime, timezone
from pathlib import Path

import profit_model
from closes import get_closes
from common import fetch_all, finish_run

TABLE_FILE = Path(__file__).with_name("outlook_table.json")
FLAT = 0.03                     # تغير الدخل والربح معًا ضمن 3% = ربع متساوٍ
OPTIMISTIC, NEGATIVE = 65, 45   # حدود التسمية من احتمال تحسن الربح
PRICE_HORIZONS = (3, 6, 12)
NAMES = (
    ["outlook_quarter_%d" % i for i in range(1, 5)]
    + ["outlook_profit_1", "outlook_profit_2"]
    + [f"outlook_price_{h}_{k}" for h in PRICE_HORIZONS for k in ("low", "mid", "high")])
INPUTS = ("quarterlyTotalRevenue", "quarterlyNetIncome")


def shift_quarter(label, count):
    """label بصيغة 2026-09"""

    index = int(label[:4]) * 12 + int(label[5:7]) - 1 + 3 * count
    return f"{index // 12}-{index % 12 + 1:02d}"


def quarter_state(revenue, income, label):
    """1 جيد، 0 متساوٍ، -1 سيئ مقارنة بالربع نفسه من السنة السابقة. None = ناقص."""

    before = shift_quarter(label, -4)
    if any(key not in series for key in (label, before) for series in (revenue, income)):
        return None
    if revenue[label] <= 0 or revenue[before] <= 0:
        return None
    sales = revenue[label] / revenue[before] - 1
    change = income[label] - income[before]
    profit = change / abs(income[before]) if income[before] else (1.0 if change > 0 else -1.0)
    if abs(sales) <= FLAT and abs(profit) <= FLAT:
        return 0
    better = (sales > 0) + (profit > 0) + (
        income[label] / revenue[label] > income[before] / revenue[before])
    return 1 if better >= 2 else -1


def states(data, label):
    """آخر 4 أرباع، الأحدث أولًا، أو None إن نقص أحدها."""

    revenue, income = (
        {str(p)[:7]: v for p, v in data.get(name, {}).items()} for name in INPUTS)
    found = [quarter_state(revenue, income, shift_quarter(label, -i)) for i in range(4)]
    return None if None in found else found


def pattern(found):
    total = sum(found)
    level = -2 if total <= -3 else -1 if total < 0 else 0 if total == 0 else 1 if total < 3 else 2
    return f"{level}/{found[0]}"


def score_band(score, limits):
    return int(score > limits[0]) + int(score > limits[1])


def next_profit(data, label, closes, trained):
    """احتمال تحسن ربح الربع القادم، أو None إن نقص ربع أو سعر."""

    if not closes:
        return None
    revenue, income = (
        {str(p)[:7]: v for p, v in data.get(name, {}).items()} for name in INPUTS)
    values = profit_model.features(
        revenue, income, states(data, label), closes, label, max(closes))
    return None if values is None else profit_model.chance(trained, values)


def outlook(data, label, model, score, price, table, profit=None):
    """{مؤشر: قيمة}. الناقص None. profit من next_profit."""

    values = dict.fromkeys(NAMES)
    found = states(data, label)
    if found:
        for i, state in enumerate(found, 1):
            values[f"outlook_quarter_{i}"] = float(state)
        values["outlook_profit_2"] = table["profit"]["2"].get(pattern(found))
    values["outlook_profit_1"] = profit
    if price and score is not None:
        group = f"{model}/{score_band(score, table['score_limits'])}"
        for months in PRICE_HORIZONS:
            changes = table["price"][str(months)].get(group)
            if changes:
                for key, change in zip(("low", "mid", "high"), changes):
                    values[f"outlook_price_{months}_{key}"] = price * (1 + change / 100)
    return values


def stance(profit):
    if profit is None:
        return None
    return "متفائل" if profit >= OPTIMISTIC else "سلبي" if profit < NEGATIVE else "متحفظ"


def load_table(path=TABLE_FILE):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def analyze(supabase, stock, table, trained, today):
    metrics = fetch_all(
        lambda: supabase.table("financial_metrics")
        .select("metric_name,metric_value,period_end").eq("stock_id", stock["id"])
        .in_("metric_name", ["decision_score", "valuation_price"]),
        ("period_end", "metric_name"))
    periods = [m["period_end"] for m in metrics if m["metric_name"] == "decision_score"]
    if not periods:
        return "skipped"
    period = max(periods)
    latest = {m["metric_name"]: float(m["metric_value"]) for m in metrics
              if m["period_end"] == period and m["metric_value"] is not None}

    data = {}
    for row in fetch_all(
            lambda: supabase.table("financial_statements").select("metric,period_end,value")
            .eq("stock_id", stock["id"]).in_("metric", list(INPUTS)),
            ("period_end", "metric")):
        if row["value"] is not None:
            data.setdefault(row["metric"], {})[str(row["period_end"])[:10]] = float(row["value"])

    label, problem, closes = str(period)[:7], None, None
    try:
        closes = get_closes(stock["symbol"], today)
    except Exception as error:   # يُحفظ الباقي، ثم يُبلغ عن الخطأ
        problem = error
    values = outlook(data, label, stock.get("analysis_model") or "standard",
                     latest.get("decision_score"), latest.get("valuation_price"), table,
                     next_profit(data, label, closes, trained))
    now = datetime.now(timezone.utc).isoformat()
    # الفارغ يُكتب NULL حتى لا يبقى توقع قديم
    supabase.table("financial_metrics").upsert(
        [{"stock_id": stock["id"], "metric_name": name, "metric_value": value,
          "period_end": period, "calculated_at": now} for name, value in values.items()],
        on_conflict="stock_id,metric_name,period_end").execute()
    if problem:
        raise problem
    print(f"🔮 {stock['symbol']} | {stance(values['outlook_profit_1'])} | "
          f"تحسن الربح القادم={values['outlook_profit_1']}% | "
          f"6 أشهر={values['outlook_price_6_low']} إلى {values['outlook_price_6_high']}", flush=True)
    return "success"


def run_outlook():
    from supabase import create_client
    supabase = create_client(
        os.environ["SUPABASE_URL"],
        os.environ.get("SUPABASE_SECRET_KEY") or os.environ["SUPABASE_KEY"])
    stocks = (supabase.table("stocks").select("id,symbol,analysis_model")
              .eq("is_active", True).order("id").execute().data or [])
    table, trained, results = load_table(), profit_model.load_model(), []
    today = datetime.now(timezone.utc).date()
    for stock in stocks:
        try:
            status = analyze(supabase, stock, table, trained, today)
        except Exception as error:
            print(f"🔴 {stock['symbol']}: {error}", flush=True)
            status = "error"
        results.append({"symbol": stock["symbol"], "status": status})
    finish_run("outlook", results)


if __name__ == "__main__":
    run_outlook()
