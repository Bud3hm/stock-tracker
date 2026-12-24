"""
تحليل حي لأسهم محددة دون لمس قاعدة الإنتاج:
Yahoo حقيقي + قاعدة مؤقتة في الذاكرة + نفس محركات النظام.

python tools/analyze_symbols.py 1831.SR:standard:مهارة 1180.SR:bank:"البنك الأهلي"
"""

import contextlib
import io
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
os.environ.update(SUPABASE_URL="http://memory", SUPABASE_SECRET_KEY="memory")
os.environ.pop("TICKER_SYMBOL", None)

import supabase  # noqa: E402

from fakes import FakeSupabase, stock  # noqa: E402

NEWS_EXTRA = {
    "1180.SR": {
        "symbol": "1180.SR", "code": "1180", "name_en": "Saudi National Bank",
        "name_ar": "البنك الأهلي السعودي",
        "aliases": ["saudi national bank", "snb", "البنك الأهلي السعودي"],
    },
}


def emit(label, value):
    print(f"@@{label} {json.dumps(value, ensure_ascii=False, default=str)}", flush=True)


def main(arguments):
    stocks = []
    for index, argument in enumerate(arguments, start=1):
        symbol, model, name = argument.split(":")
        stocks.append({**stock(index, symbol, model), "company_name": name})

    db = FakeSupabase(stocks)
    supabase.create_client = lambda *_: db

    import bank_metrics
    import bank_signal_engine
    import data_quality_engine
    import decision_engine
    import financial_data
    import financial_metrics
    import price_data
    import saudi_news_adapter as news
    import scoring_engine
    import signal_engine
    import turning_point_engine

    financial_data.run_financial_pipeline()

    models = {s["analysis_model"] for s in stocks}
    stages = [financial_metrics.run_metrics_pipeline, bank_metrics.run_bank_metrics,
              scoring_engine.run_scoring_engine, signal_engine.run_all_active_stocks]
    if "bank" in models:
        stages.append(bank_signal_engine.run_all_active_banks)
    stages += [turning_point_engine.run_turning_point_engine,
               data_quality_engine.run_data_quality_engine,
               decision_engine.run_decision_engine]
    for stage in stages:
        stage()

    for item in stocks:
        symbol, stock_id = item["symbol"], item["id"]
        raw = {}
        for row in db.tables["financial_statements"]:
            if row["stock_id"] == stock_id:
                raw.setdefault(row["period_type"], {}).setdefault(
                    row["period_end"], {})[row["metric"]] = row["value"]
        for period_type, periods in raw.items():
            for period in sorted(periods):
                emit(f"RAW {symbol} {period_type} {period}", periods[period])
        for period in sorted(raw.get("3M", {}))[-2:]:
            emit(f"METRICS {symbol} {period}", {
                k: round(v, 3) for k, v in db.metrics(stock_id, period).items()
                if v is not None})

        try:
            chart = price_data.get_stock_data(symbol)["chart"]["result"][0]
            emit(f"PRICE {symbol}", chart["meta"])
        except Exception as error:
            emit(f"PRICE_ERROR {symbol}", repr(error))

        company = NEWS_EXTRA.get(symbol) or next(
            (c for c in news.TEST_COMPANIES if c["symbol"] == symbol), None)
        if company:
            news.NEWS_LOOKBACK_DAYS = 90
            with contextlib.redirect_stdout(io.StringIO()):
                found = news.fetch_company_candidates(company)
            emit(f"NEWS_STATUS {symbol}", [found["status"], len(found["items"])])
            for entry in found["items"][:30]:
                verdict = news.material_filter(company, entry)
                emit(f"NEWS {symbol}", [entry["published_at"][:10], entry["publisher"],
                                        entry["title"], verdict["reason"],
                                        verdict.get("event_type")])


if __name__ == "__main__":
    main(sys.argv[1:])
