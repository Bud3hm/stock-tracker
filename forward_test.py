"""
الاختبار الفعلي للأمام: هل صدقت الدرجة بعد 90 يومًا؟ وهل صدق القرار بعد 6 أشهر؟

المنهج مكتوب قبل النتائج في docs/FORWARD_TEST_PLAN.md. القياس من سجل القرارات
(decision_ledger)، و`score_snapshots` نسخة ثانية مستقلة للدرجة. لا يغير أي درجة.
"""

import os
import statistics
import sys
from datetime import date, datetime, timedelta, timezone

from supabase import create_client

from common import fetch_all
from confidence import pair_accuracy

supabase = create_client(
    os.environ["SUPABASE_URL"],
    os.environ.get("SUPABASE_SECRET_KEY") or os.environ["SUPABASE_KEY"],
)

HORIZON_DAYS = 90
ADVICE_DAYS = 182           # المدة نفسها التي قيست عليها نسبة القرار في الموقع
LATE_DAYS = 15              # أقصى تأخر لسعر المقارنة عن يوم الاستحقاق
CAPITAL_CHANGE = 0.05       # تغير عدد الأسهم: السعران غير قابلين للمقارنة
MIN_COMPANIES = 10
NAMES = ("decision_score", "valuation_price", "valuation_shares_estimate")


def today_rows(stocks, today, version):
    rows = []
    for stock in stocks:
        metrics = fetch_all(
            lambda: supabase.table("financial_metrics")
            .select("metric_name,metric_value,period_end,calculated_at")
            .eq("stock_id", stock["id"]).in_("metric_name", list(NAMES)),
            ("period_end", "metric_name"))
        periods = [m["period_end"] for m in metrics if m["metric_name"] == NAMES[0]]
        if not periods:
            continue
        latest = {m["metric_name"]: m for m in metrics
                  if m["period_end"] == max(periods) and m["metric_value"] is not None}
        # سعر لم يُحدّث اليوم لا يُسجل كأنه سعر اليوم
        if any(name not in latest
               or str(latest[name].get("calculated_at"))[:10] != today.isoformat()
               for name in NAMES[:2]):
            continue
        shares = latest.get(NAMES[2])
        rows.append({
            "stock_id": stock["id"], "snapshot_date": today.isoformat(),
            "period_end": max(periods),
            "decision_score": float(latest[NAMES[0]]["metric_value"]),
            "price": float(latest[NAMES[1]]["metric_value"]),
            "shares_estimate": float(shares["metric_value"]) if shares else None,
            "code_version": version,
        })
    return rows


def matured_pairs(dates, days=HORIZON_DAYS):
    """[(أول قرار من كل شهر، أول قرار بعد المدة منه)]"""

    pairs, months = [], set()
    for start in sorted(dates):
        if start[:7] in months:
            continue
        months.add(start[:7])
        due = date.fromisoformat(start) + timedelta(days=days)
        limit = (due + timedelta(days=LATE_DAYS)).isoformat()
        end = next((d for d in sorted(dates) if due.isoformat() <= d <= limit), None)
        if end:
            pairs.append((start, end))
    return pairs


def total_return(first, last):
    """
    عائد شامل التوزيعات بين قرارين. Yahoo يخفض الأسعار المعدلة القديمة بعد كل توزيع،
    فنسبة تغير الشهر نفسه بين النسختين هي أثر التوزيعات بعد القرار الأول.
    """

    before, after = first["closes"], last["closes"]
    known = [m for m in before if m < first["date"][:7] and after.get(m)]
    if not known:
        return None
    month = max(known)
    return 100 * (last["price"] / first["price"] * before[month] / after[month] - 1)


def matured_groups(rows, days, name):
    """[{شركة: (قيمة name، العائد)}] لكل تاريخ بدء اكتملت مدته."""

    by_date = {}
    for row in rows:
        by_date.setdefault(row["date"], {})[row["stock_id"]] = row

    groups = []
    for start, end in matured_pairs(by_date, days):
        group = {}
        for stock_id, first in by_date[start].items():
            last = by_date[end].get(stock_id)
            if not last or first[name] is None or not first["shares"] or not last["shares"]:
                continue
            if abs(last["shares"] / first["shares"] - 1) > CAPITAL_CHANGE:
                continue
            gain = total_return(first, last)
            if gain is not None:
                group[stock_id] = (first[name], gain)
        if len(group) >= MIN_COMPANIES:
            groups.append(group)
    return groups


def read_decisions():
    """(عدد الأيام، أولها، صفوف التواريخ اللازمة للقياس). أول تشغيل في اليوم هو المحتسب."""

    runs = {}
    for row in fetch_all(
            lambda: supabase.table("decision_ledger").select("decision_date,run_id,recorded_at"),
            ("recorded_at", "run_id", "stock_id")):
        runs.setdefault(str(row["decision_date"])[:10], row["run_id"])
    needed = {d for days in (HORIZON_DAYS, ADVICE_DAYS)
              for pair in matured_pairs(runs, days) for d in pair}
    rows = []
    for day in sorted(needed):
        for row in (supabase.table("decision_ledger").select("stock_id,record")
                    .eq("run_id", runs[day]).order("stock_id").execute().data or []):
            record, values = row["record"], row["record"]["values"]
            if record["stale"] or not values.get("valuation_price"):
                continue
            rows.append({
                "stock_id": row["stock_id"], "date": day, "closes": record["closes"],
                "price": values["valuation_price"],
                "shares": values.get("valuation_shares_estimate"),
                "score": values.get("decision_score"), "points": values.get("advisor_points")})
    return len(runs), min(runs, default=None), rows


def ranking(groups):
    accuracy, low, high = pair_accuracy(groups) if groups else (None, None, None)
    return {"dates": len(groups), "accuracy": accuracy, "low": low, "high": high}


def entry_result(groups):
    """قرارات الدخول وحدها: كم تفوق على وسيط الشركات نفسها، وكم ارتفع فعلًا."""

    found = []
    for group in groups:
        middle = statistics.median(gain for _, gain in group.values())
        found += [(gain > middle, gain) for points, gain in group.values() if points >= 1]
    return {
        "dates": len(groups), "cases": len(found),
        "beat": round(100 * statistics.mean(b for b, _ in found), 1) if found else None,
        "up": round(100 * statistics.mean(g > 0 for _, g in found), 1) if found else None,
        "mean": round(statistics.mean(g for _, g in found), 1) if found else None}


def forward_results():
    """{"score": ..., "advice": ...}. القيمة None = السجل غير متاح."""

    try:
        days, since, rows = read_decisions()
    except Exception as error:
        print(f"::warning::forward_test: تعذرت قراءة decision_ledger: {error}", flush=True)
        return {"score": None, "advice": None}
    base = {"days": days, "since": since}
    return {
        "score": {**base, **ranking(matured_groups(rows, HORIZON_DAYS, "score"))},
        "advice": {**base, **ranking(matured_groups(rows, HORIZON_DAYS, "points")),
                   "entry": entry_result(matured_groups(rows, ADVICE_DAYS, "points"))}}


def run_forward_test():
    today = datetime.now(timezone.utc).date()
    stocks = (
        supabase.table("stocks").select("id,symbol")
        .eq("is_active", True).order("id").execute().data or [])
    rows = today_rows(stocks, today, os.environ.get("GITHUB_SHA", "")[:7] or None)
    if len(rows) < len(stocks):
        print(f"::warning::forward_test: {len(rows)}/{len(stocks)} شركة لها درجة وسعر اليوم")
    if rows:
        try:
            supabase.table("score_snapshots").upsert(
                rows, on_conflict="stock_id,snapshot_date", ignore_duplicates=True).execute()
        except Exception as error:
            print(f"::warning::لم يُحفظ سجل الاختبار الفعلي "
                  f"(هل نُفذ db/score_snapshots.sql؟): {error}", flush=True)
            return None
    results = forward_results()
    print(f"🧭 الاختبار الفعلي: {results}", flush=True)
    return results if rows and results["score"] else None


if __name__ == "__main__":
    sys.exit(0 if run_forward_test() else 1)
