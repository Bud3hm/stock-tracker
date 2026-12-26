"""
الاختبار الفعلي للأمام: يحفظ درجة اليوم وسعرها، ثم يقيس بعد 90 يومًا هل صدقت.

السجل إضافة فقط (db/score_snapshots.sql). للقياس، ولا يغير أي درجة.
"""

import os
from datetime import date, datetime, timedelta, timezone

from supabase import create_client

from common import fetch_all
from confidence import pair_accuracy

supabase = create_client(
    os.environ["SUPABASE_URL"],
    os.environ.get("SUPABASE_SECRET_KEY") or os.environ["SUPABASE_KEY"],
)

HORIZON_DAYS = 90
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


def matured_pairs(dates):
    """[(أول لقطة من كل شهر، أول لقطة بعد 90 يومًا منها)]"""

    pairs, months = [], set()
    for start in sorted(dates):
        if start[:7] in months:
            continue
        months.add(start[:7])
        due = date.fromisoformat(start) + timedelta(days=HORIZON_DAYS)
        limit = (due + timedelta(days=LATE_DAYS)).isoformat()
        end = next((d for d in sorted(dates) if due.isoformat() <= d <= limit), None)
        if end:
            pairs.append((start, end))
    return pairs


def matured_groups(rows):
    """[{شركة: (درجة، عائد 90 يومًا)}] لكل لقطة اكتملت مدتها."""

    by_date = {}
    for row in rows:
        by_date.setdefault(str(row["snapshot_date"])[:10], {})[row["stock_id"]] = row

    groups = []
    for start, end in matured_pairs(by_date):
        group = {}
        for stock_id, first in by_date[start].items():
            last = by_date[end].get(stock_id)
            before, after = first["shares_estimate"], last and last["shares_estimate"]
            if not last or not before or not after:
                continue
            if abs(float(after) / float(before) - 1) > CAPITAL_CHANGE:
                continue
            group[stock_id] = (
                float(first["decision_score"]),
                100 * (float(last["price"]) / float(first["price"]) - 1))
        if len(group) >= MIN_COMPANIES:
            groups.append(group)
    return groups


def read_snapshots():
    return fetch_all(
        lambda: supabase.table("score_snapshots").select(
            "stock_id,snapshot_date,decision_score,price,shares_estimate"),
        ("snapshot_date", "stock_id"))


def forward_summary():
    """None = الجدول غير متاح."""

    try:
        rows = read_snapshots()
    except Exception:
        return None
    groups = matured_groups(rows)
    accuracy, low, high = pair_accuracy(groups) if groups else (None, None, None)
    return {
        "days": len({str(r["snapshot_date"])[:10] for r in rows}),
        "since": min((str(r["snapshot_date"])[:10] for r in rows), default=None),
        "dates": len(groups), "accuracy": accuracy, "low": low, "high": high}


def advice_summary():
    """القياس نفسه لقرارات المستشار، من نسخ الموقع اليومية. None = الجدول غير متاح."""

    try:
        dates = [str(r["snapshot_date"])[:10] for r in fetch_all(
            lambda: supabase.table("site_snapshots").select("snapshot_date"), ("snapshot_date",))]
        # النسخ كبيرة: تُقرأ التواريخ اللازمة فقط
        needed = sorted({d for pair in matured_pairs(dates) for d in pair})
        saved = fetch_all(
            lambda: supabase.table("site_snapshots").select("snapshot_date,payload")
            .in_("snapshot_date", needed), ("snapshot_date",)) if needed else []
    except Exception:
        return None
    rows = [
        {"stock_id": c["symbol"], "snapshot_date": s["snapshot_date"], "price": c["price"],
         "decision_score": c["advice"]["points"], "shares_estimate": c.get("shares")}
        for s in saved for c in s["payload"]["companies"] if c.get("advice") and c.get("price")]
    groups = matured_groups(rows)
    accuracy, low, high = pair_accuracy(groups) if groups else (None, None, None)
    return {"days": len(dates), "since": min(dates, default=None), "dates": len(groups),
            "accuracy": accuracy, "low": low, "high": high}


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
    summary = forward_summary()
    print(f"🧭 الاختبار الفعلي: {summary}", flush=True)
    return summary


if __name__ == "__main__":
    run_forward_test()
