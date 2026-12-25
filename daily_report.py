"""
تقرير يومي مقروء: الترتيب والتقييم السعري والأخبار في صفحة التشغيل على GitHub.

قراءة فقط. يُكتب في GITHUB_STEP_SUMMARY، وإلا يُطبع.
"""

import os
from datetime import datetime, timedelta, timezone

from supabase import create_client

from common import fetch_all

supabase = create_client(
    os.environ["SUPABASE_URL"],
    os.environ.get("SUPABASE_SECRET_KEY") or os.environ["SUPABASE_KEY"],
)

NEWS_DAYS = 14
EXPENSIVE_PE = 40
EXPENSIVE_PERCENTILE = 80
STRONG_SCORE = 70

METRICS = [
    "decision_score", "score_opportunity_score", "score_risk_score",
    "data_quality_score", "valuation_price", "valuation_pe", "valuation_pb",
    "valuation_pe_percentile", "valuation_earnings_yield",
]

EVENT_NAMES = {
    "acquisition_merger": "استحواذ", "capital_action": "رأس المال",
    "credit_rating": "تصنيف ائتماني", "contract_award": "عقد",
    "dividend": "توزيعات", "financing_debt": "تمويل",
    "financial_results": "نتائج مالية", "legal_regulatory": "نظامي",
    "operational_event": "تشغيلي", "expansion": "توسع",
    "management_change": "إدارة",
}


def latest_metrics(stock_id):
    """كل المؤشرات من فترة آخر قرار، حتى لا يختلط ربعان."""

    rows = fetch_all(
        lambda: supabase.table("financial_metrics")
        .select("metric_name,metric_value,period_end")
        .eq("stock_id", stock_id)
        .in_("metric_name", METRICS),
        ("period_end", "metric_name"),
    )
    periods = [r["period_end"] for r in rows if r["metric_name"] == "decision_score"]
    if not periods:
        return None, {}
    period = max(periods)
    return period, {
        r["metric_name"]: float(r["metric_value"])
        for r in rows
        if r["period_end"] == period and r["metric_value"] is not None
    }


def recent_news(since):
    rows = fetch_all(
        lambda: supabase.table("company_news")
        .select("stock_id,published_at,title,source_url,event_type,source_name,external_id"),
        ("stock_id", "source_name", "external_id"),
    )
    return sorted(
        (r for r in rows if r["published_at"] and r["published_at"] >= since.isoformat()),
        key=lambda r: r["published_at"], reverse=True)


def number(value, digits=0, suffix=""):
    return "—" if value is None else f"{value:,.{digits}f}{suffix}"


def cell(text):
    """نص خارجي داخل Markdown: لا يكسر الجدول ولا يحقن HTML أو روابط."""

    text = " ".join(str(text or "").split())
    for char in "\\`*_[]<>|#@":
        text = text.replace(char, " " if char in "`<>@" else "\\" + char)
    return text


def notes(values):
    pe = values.get("valuation_pe")
    percentile = values.get("valuation_pe_percentile")
    found = []
    if values.get("valuation_earnings_yield", 0) < 0:
        found.append("خسارة آخر 12 شهرًا")
    if values.get("decision_score", 0) >= STRONG_SCORE and pe and pe > EXPENSIVE_PE:
        found.append("درجة عالية وسعر مرتفع")
    elif percentile is not None and percentile >= EXPENSIVE_PERCENTILE:
        found.append("أغلى من معظم تاريخها")
    if values.get("data_quality_score", 100) < 70:
        found.append("بيانات ناقصة")
    return "، ".join(found)


def build_report(companies, news, now):
    """companies: [(stock, period, values)]"""

    ranked = sorted(
        (c for c in companies if "decision_score" in c[2]),
        key=lambda c: c[2]["decision_score"], reverse=True)
    names = {stock["id"]: stock["company_name"] for stock, _, _ in companies}
    lines = [
        '<div dir="rtl">', "",
        f"## تقرير الأسهم — {now + timedelta(hours=3):%Y-%m-%d %H:%M} بتوقيت الرياض", "",
        "| # | الشركة | الدرجة | الفرصة | المخاطر | السعر | مكرر الربح "
        "| أغلى من تاريخها | القوائم حتى | ملاحظة |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for rank, (stock, period, v) in enumerate(ranked, 1):
        lines.append(
            f"| {rank} | {cell(stock['company_name'])} ({stock['symbol'][:4]}) "
            f"| **{number(v['decision_score'])}** "
            f"| {number(v.get('score_opportunity_score'))} "
            f"| {number(v.get('score_risk_score'))} "
            f"| {number(v.get('valuation_price'), 2)} "
            f"| {number(v.get('valuation_pe'), 1)} "
            f"| {number(v.get('valuation_pe_percentile'), 0, '%')} "
            f"| {period} | {notes(v)} |")

    missing = [cell(s["company_name"]) for s, _, v in companies if "decision_score" not in v]
    if missing:
        lines += ["", f"بلا درجة: {'، '.join(missing)}"]

    lines += ["", f"### أحداث آخر {NEWS_DAYS} يومًا", ""]
    if news is None:
        lines.append("تعذر قراءة الأخبار.")
    elif not news:
        lines.append("لا توجد أحداث جوهرية.")
    for item in news or []:
        url = item.get("source_url") or ""
        title = cell(item["title"])
        if url.startswith("https://") and not set(url) & set(" ()<>\"'"):
            title = f"[{title}]({url})"
        lines.append(
            f"- {item['published_at'][:10]} · **{cell(names.get(item['stock_id']))}** · "
            f"{EVENT_NAMES.get(item['event_type'], cell(item['event_type']))}: {title}")

    lines += [
        "",
        "الدرجة تقيس الأرقام المالية فقط، ولا يدخل فيها السعر ولا الأخبار. "
        "ليست توصية شراء أو بيع.",
        "", "</div>", "",
    ]
    return "\n".join(lines)


def run_daily_report():
    now = datetime.now(timezone.utc)
    stocks = (
        supabase.table("stocks").select("id,symbol,company_name")
        .eq("is_active", True).order("id").execute().data or []
    )
    companies = [(stock, *latest_metrics(stock["id"])) for stock in stocks]
    try:
        news = recent_news(now - timedelta(days=NEWS_DAYS))
    except Exception as error:
        print(f"::warning::تعذرت قراءة company_news: {error}", flush=True)
        news = None

    report = build_report(companies, news, now)
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as file:
            file.write(report)
    else:
        print(report)
    print(f"📋 التقرير جاهز: {len(companies)} شركة", flush=True)
    return report


if __name__ == "__main__":
    run_daily_report()
