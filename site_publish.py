"""
نسخة يومية جاهزة للموقع الخاص في site_snapshots (db/site_access.sql).

كل الحساب هنا وفي المحركات. الموقع يعرض فقط، ولا يقرأ جداول التحليل.
"""

import math
from datetime import datetime, timedelta, timezone

import advisor
import daily_report as report
import outlook
import profit_model
from common import fetch_all
from confidence import load_evidence, missing_needs, model_coverage
from fair_value import REASONS
from forward_test import advice_summary, forward_summary

SCHEMA_VERSION = 5
EXCEPTIONAL = next(k for k, v in REASONS.items() if v == "ربح استثنائي")
QUARTERS_SHOWN = 8
STATEMENT_ITEMS = {"quarterlyTotalRevenue": "revenue", "quarterlyNetIncome": "net_income"}


def clean(value, digits=2):
    if value is None or not math.isfinite(value):
        return None
    return round(value, digits)


def quarters(stock_id):
    rows = fetch_all(
        lambda: report.supabase.table("financial_statements")
        .select("metric,period_end,value").eq("stock_id", stock_id)
        .in_("metric", list(STATEMENT_ITEMS)),
        ("period_end", "metric"))
    found = {}
    for row in rows:
        if row["value"] is not None:
            found.setdefault(str(row["period_end"])[:10], {})[
                STATEMENT_ITEMS[row["metric"]]] = float(row["value"])
    return [{"period": p, **found[p]} for p in sorted(found)[-QUARTERS_SHOWN:]]


def safe_url(url):
    url = str(url or "")
    return url if url.startswith("https://") and not set(url) & set(" ()<>\"'") else None


def outlook_view(values):
    states = [values.get(f"outlook_quarter_{i}") for i in range(1, 5)]
    profit = values.get("outlook_profit_1")
    return {
        "quarters": None if None in states else [int(s) for s in states],
        "profit_1": clean(profit, 0), "profit_2": clean(values.get("outlook_profit_2"), 0),
        "stance": outlook.stance(profit), "sure": profit_model.is_sure(profit),
        "price": [
            {"months": months, **{k: clean(values.get(f"outlook_price_{months}_{k}"))
                                  for k in ("low", "mid", "high")}}
            for months in outlook.PRICE_HORIZONS
            if values.get(f"outlook_price_{months}_mid") is not None]}


def advice_view(values, model, table):
    total = values.get("advisor_points")
    if total is None or values.get("valuation_price") is None:
        return None
    # رخص السهم مضلل إن كان ربح آخر سنة غير متكرر. لم يُقس أثره، فيُعرض ولا يغير النقاط
    caution = ("ربح آخر سنة استثنائي وقد لا يتكرر، فالسهم قد يبدو أرخص وأقوى مما هو. راجعه قبل الدخول."
               if values.get("valuation_fair_status") == EXCEPTIONAL else None)
    return {**{name: clean(values.get(f"advisor_{name}")) for name in advisor.DETAILS},
            "caution": caution, "points": int(total), "level": advisor.level(total),
            "proven": (table["models"].get(model, {}).get("low") or 0) > 0,
            "signals": {name: clean(values.get(f"advisor_{name}"), 0) for name in advisor.SIGNALS}}


def company_view(stock, period, values, trust):
    status = values.get("valuation_fair_status")
    fair = None
    if status == 0:
        fair = {key: clean(values.get(f"valuation_{name}")) for key, name in (
            ("low", "fair_low"), ("base", "fair_base"), ("high", "fair_high"),
            ("rate_effect", "sensitivity_rate"), ("growth_effect", "sensitivity_growth"))}
    return {
        "symbol": stock["symbol"][:4], "name": stock["company_name"],
        "sector": stock.get("sector"),
        "model": stock.get("analysis_model") or "standard", "period": period,
        **{key: clean(values.get(name)) for key, name in (
            ("score", "decision_score"), ("opportunity", "score_opportunity_score"),
            ("risk", "score_risk_score"), ("price", "valuation_price"), ("shares", "valuation_shares_estimate"),
            ("pe", "valuation_pe"), ("pb", "valuation_pb"),
            ("pe_percentile", "valuation_pe_percentile"))},
        "fair": fair,
        "fair_reason": None if status in (None, 0) else REASONS.get(int(status)),
        "outlook": outlook_view(values),
        "advice": advice_view(values, stock.get("analysis_model") or "standard", advisor.load_table()),
        "sector_metrics": [
            {"title": title, "value": clean(values[key])}
            for key, title in report.SECTOR_METRICS.items() if key in values],
        "verified": clean(trust.verified, 0) if trust else None,
        "latest_verified": clean(trust.latest_verified, 0) if trust else None,
        "note": report.notes(values), "quarters": quarters(stock["id"]),
    }


def build_payload(stocks, now):
    trust = {}
    try:
        trust = {s["id"]: report.data_trust(s) for s in stocks}
    except Exception as error:
        print(f"::warning::site: تعذرت قراءة statement_checks: {error}", flush=True)
    try:
        news = report.recent_news(now - timedelta(days=report.NEWS_DAYS))
    except Exception as error:
        print(f"::warning::site: تعذرت قراءة company_news: {error}", flush=True)
        news = None

    companies = [
        company_view(s, *report.latest_metrics(s["id"]), trust.get(s["id"])) for s in stocks]
    companies.sort(key=lambda c: (c["score"] is None, -(c["score"] or 0)))
    known = [t for t in trust.values() if t]
    names = {s["id"]: s for s in stocks}
    evidence = load_evidence() or {}
    return {
        "schema": SCHEMA_VERSION, "generated_at": now.isoformat(timespec="seconds"),
        "companies": companies,
        "news": None if news is None else [{
            "symbol": names[n["stock_id"]]["symbol"][:4], "date": n["published_at"][:10],
            "company": names[n["stock_id"]]["company_name"],
            "event": report.EVENT_NAMES.get(n["event_type"], n["event_type"]),
            "title": n["title"], "url": safe_url(n.get("source_url"))}
            for n in news if n["stock_id"] in names],
        "confidence": {
            "compared": sum(t.compared for t in known), "agreed": sum(t.agreed for t in known),
            "verified": clean(sum(t.verified for t in known) / len(known), 0) if known else None,
            "models": [{"model": m, "coverage": clean(model_coverage(m), 0),
                        "missing": missing_needs(m)}
                       for m in sorted({c["model"] for c in companies})],
            "signal": (evidence.get("horizons") or {}).get("3"),
            "signal_companies": evidence.get("companies"),
            "out_of_sample": evidence.get("sample") == "out_of_sample",
            "valuation": evidence.get("valuation_range_3m"),
            "outlook": outlook.load_table()["check"], "profit": profit_model.load_model()["check"],
            "advisor": advisor.load_table(),
            "score_limits": outlook.load_table()["score_limits"],
            "forward": forward_summary(), "advice_forward": advice_summary(),
        },
    }


def publish():
    now = datetime.now(timezone.utc)
    stocks = (
        report.supabase.table("stocks").select("id,symbol,company_name,sector,analysis_model")
        .eq("is_active", True).order("id").execute().data or [])
    payload = build_payload(stocks, now)
    try:
        report.supabase.table("site_snapshots").upsert(
            {"snapshot_date": now.date().isoformat(), "payload": payload,
             "created_at": now.isoformat()}, on_conflict="snapshot_date").execute()
    except Exception as error:
        # الموقع عرض فقط: غياب جدوله لا يوقف التحليل
        print(f"::warning::لم تُحفظ نسخة الموقع (هل نُفذ db/site_access.sql؟): {error}",
              flush=True)
        return None
    print(f"🌐 نسخة الموقع محفوظة: {len(payload['companies'])} شركة", flush=True)
    return payload


if __name__ == "__main__":
    publish()
