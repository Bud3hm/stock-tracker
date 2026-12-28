"""
سجل القرارات: كل قرار مع كل رقم بُني عليه ورقم نسخة الكود (db/decision_ledger.sql).

إضافة فقط، ولكل تشغيل سجله. بعد الحفظ يُقرأ السجل من القاعدة ويُعاد حساب القرار منه وحده،
فيثبت كل يوم أن القرار قابل للاستعادة. لا يغير درجة ولا قرارًا.
"""

import hashlib
import json
import os
import sys
from datetime import datetime, timedelta, timezone

from supabase import create_client

import advisor
import outlook
import profit_model
from closes import get_prices
from common import fetch_all
from fair_value import trailing_sums

supabase = create_client(
    os.environ["SUPABASE_URL"],
    os.environ.get("SUPABASE_SECRET_KEY") or os.environ["SUPABASE_KEY"],
)

FRESH = timedelta(hours=6)      # مؤشر أقدم من هذا لم يُحسب في هذا التشغيل
DAILY = ("valuation_", "outlook_", "advisor_")
# ما يجب أن يُحسب اليوم حتى يُحتسب القرار
REQUIRED = ("decision_score", "valuation_price", "outlook_profit_1", "advisor_points")
KINDS = ("statements", "checks", "metrics")
CHECK_FIELDS = ("item", "period_type", "period_end", "value", "source", "status", "derived",
                "yahoo_value", "stockanalysis_value", "official_value")


def pack(rows):
    """(بصمة، نص). النص نفسه يعطي البصمة نفسها، فلا يُحفظ مرتين."""

    text = json.dumps(sorted(rows), ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest(), text


def number(value):
    return None if value is None else float(value)


def read_inputs(stock, now):
    """(الفترة، مؤشرات اليوم، المدخلات الثابتة، أسماء القديم)"""

    metrics = fetch_all(
        lambda: supabase.table("financial_metrics")
        .select("metric_name,metric_value,period_end,calculated_at").eq("stock_id", stock["id"]),
        ("period_end", "metric_name"))
    periods = [str(m["period_end"])[:10] for m in metrics if m["metric_name"] == "decision_score"]
    period = max(periods, default=None)
    current = {m["metric_name"]: m for m in metrics if str(m["period_end"])[:10] == period}

    def is_old(name):
        stamp = current.get(name, {}).get("calculated_at")
        return stamp is None or now - datetime.fromisoformat(str(stamp)) > FRESH

    statements = fetch_all(
        lambda: supabase.table("financial_statements")
        .select("metric,period_type,period_end,value,source").eq("stock_id", stock["id"]),
        ("metric", "period_end", "period_type"))
    checks = fetch_all(
        lambda: supabase.table("statement_checks").select(",".join(CHECK_FIELDS))
        .eq("stock_id", stock["id"]), ("item", "period_end", "period_type"))
    texts = {
        "statements": [[r["metric"], r["period_type"], str(r["period_end"])[:10],
                        number(r["value"]), r.get("source")] for r in statements],
        "checks": [[str(r.get(f)) if f in ("item", "period_type", "period_end", "source", "status")
                    else r.get(f) if f == "derived" else number(r.get(f)) for f in CHECK_FIELDS]
                   for r in checks],
        "metrics": [[name, number(m["metric_value"])] for name, m in current.items()
                    if not name.startswith(DAILY)],
    }
    daily = {name: number(m["metric_value"]) for name, m in current.items()
             if name.startswith(DAILY) or name == "decision_score"}
    return period, daily, texts, [name for name in REQUIRED if is_old(name)]


def build_rows(stocks, run_id, version, now):
    """(صفوف السجل، {بصمة: مدخل})"""

    rows, inputs = [], {}
    for stock in stocks:
        period, daily, texts, stale = read_inputs(stock, now)
        try:
            prices = get_prices(stock["symbol"], now.date())
        except Exception as error:
            print(f"::warning::decision_ledger: {stock['symbol']} بلا أسعار: {error}", flush=True)
            prices = {"closes": {}, "traded": {}}
        hashes = {}
        for kind in KINDS:
            hashes[f"{kind}_hash"], text = pack([[kind, *line] for line in texts[kind]])
            inputs[hashes[f"{kind}_hash"]] = {
                "hash": hashes[f"{kind}_hash"], "kind": kind, "content": text}
        points = daily.get("advisor_points")
        rows.append({
            "run_id": run_id, "stock_id": stock["id"], "decision_date": now.date().isoformat(),
            "code_version": version, **hashes,
            "record": {
                "symbol": stock["symbol"], "model": stock.get("analysis_model") or "standard",
                "period": period, "values": daily, **prices, "stale": stale,
                "level": None if points is None or stale else advisor.level(points)}})
    return rows, inputs


def replay(row, contents):
    """يعيد حساب القرار من السجل وحده. يعيد قائمة الاختلافات."""

    for kind in KINDS:
        text = contents.get(row[f"{kind}_hash"])
        if text is None:
            return [f"{kind} غير موجود"]
        if hashlib.sha256(text.encode("utf-8")).hexdigest() != row[f"{kind}_hash"]:
            return [f"{kind} تغير"]
    record = row["record"]
    if record["stale"] or not record["closes"]:
        return []
    data, values, closes = {}, record["values"], record["closes"]
    for _, metric, _, period, value, _ in json.loads(contents[row["statements_hash"]]):
        if metric in outlook.INPUTS and value is not None:
            data.setdefault(metric, {})[period] = value
    scores = {name: value for _, name, value in json.loads(contents[row["metrics_hash"]])}
    chance = outlook.next_profit(data, record["period"][:7], closes, profit_model.load_model())
    points = advisor.points(advisor.signals(
        scores.get("decision_score"), outlook.load_table()["score_limits"], chance, closes,
        # سجلات ما قبل E-035 بُنيت على السعر المعدل وحده
        record.get("traded", closes),
        trailing_sums(data.get("quarterlyNetIncome", {})), max(closes)))
    again = {"decision_score": scores.get("decision_score"),
             "outlook_profit_1": chance, "advisor_points": points}
    return [f"{name}: {values.get(name)} ← {value}" for name, value in again.items()
            if (value is None) != (values.get(name) is None)
            or value is not None and abs(value - values[name]) > 0.01]


def read_run(run_id):
    """سجل تشغيل واحد ومدخلاته كما هي في القاعدة."""

    rows = fetch_all(
        lambda: supabase.table("decision_ledger").select("*").eq("run_id", run_id),
        ("stock_id",))
    contents = {}
    for digest in sorted({row[f"{kind}_hash"] for row in rows for kind in KINDS}):
        found = supabase.table("decision_inputs").select("hash,content").eq("hash", digest).execute()
        contents.update((r["hash"], r["content"]) for r in found.data)
    return rows, contents


def record_run():
    """يعيد True إن حُفظ كل القرارات وأُعيد حسابها من السجل بلا اختلاف."""

    now = datetime.now(timezone.utc)
    run_id = "-".join(filter(None, (
        os.environ.get("GITHUB_RUN_ID"), os.environ.get("GITHUB_RUN_ATTEMPT")))
    ) or now.strftime("local-%Y%m%dT%H%M%S")
    stocks = (supabase.table("stocks").select("id,symbol,analysis_model")
              .eq("is_active", True).order("id").execute().data or [])
    try:
        rows, inputs = build_rows(stocks, run_id, os.environ.get("GITHUB_SHA") or "local", now)
        for item in inputs.values():
            supabase.table("decision_inputs").upsert(
                item, on_conflict="hash", ignore_duplicates=True).execute()
        # insert لا upsert: تكرار التشغيل نفسه يفشل ولا يستبدل
        supabase.table("decision_ledger").insert(rows).execute()
        saved, contents = read_run(run_id)
    except Exception as error:
        print(f"::warning::لم يُحفظ سجل القرارات (هل نُفذ db/decision_ledger.sql؟): {error}",
              flush=True)
        return False

    names = {s["id"]: s["symbol"] for s in stocks}
    problems = [f"{names[r['stock_id']]}: {'، '.join(found)}"
                for r in saved if (found := replay(r, contents))]
    # قديم، أو بلا سعر، أو بلا درجة: محفوظ كما هو، ويُبلغ عنه
    undecided = [names[r["stock_id"]] for r in saved if r["record"]["level"] is None]
    for text in problems:
        print(f"::warning::decision_ledger: لا يُستعاد {text}", flush=True)
    if undecided:
        print(f"::warning::decision_ledger: بلا قرار محدث اليوم: {', '.join(undecided)}", flush=True)
    print(f"🧾 سجل القرارات: حُفظ {len(saved)}/{len(stocks)}، "
          f"وأُعيد حساب {len(saved) - len(problems) - len(undecided)} منها بلا اختلاف", flush=True)
    return len(saved) == len(stocks) > 0 and not problems and not undecided


if __name__ == "__main__":
    sys.exit(0 if record_run() else 1)
