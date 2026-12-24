"""
فحص حي للاستيراد ومقارنة المصادر، بقاعدة مؤقتة في الذاكرة (لا كتابة في الإنتاج).

python tools/check_sources.py 1831.SR:standard 1150.SR:bank
"""

import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
os.environ.update(SUPABASE_URL="http://memory", SUPABASE_SECRET_KEY="memory")

import supabase  # noqa: E402

import statement_sources as src  # noqa: E402
from fakes import FakeSupabase, stock  # noqa: E402


def show_unknown_labels(symbol, page):
    """بنود الصفحة التي لا نقرؤها، لاكتشاف تغير الموقع."""
    known = {name for names in src.PAGE_LABELS[page].values() for name in names}
    parser = src.TableParser()
    parser.feed(src.fetch_page(symbol, page, "3M"))
    labels = [src.normalize(row[0]) for table in parser.tables for row in table if row]
    print(f"@@LABELS {symbol} {page} {[x for x in labels if x not in known]}")


def main(arguments):
    stocks = [stock(i, *argument.split(":")) for i, argument in enumerate(arguments, 1)]
    db = FakeSupabase(stocks)
    supabase.create_client = lambda *_: db

    for item in {s["analysis_model"]: s for s in stocks}.values():
        show_unknown_labels(item["symbol"], "income_statement")

    import financial_data
    financial_data.run_financial_pipeline()

    for item in stocks:
        rows = [r for r in db.tables.get("statement_checks", [])
                if r["stock_id"] == item["id"]]
        by_item = defaultdict(Counter)
        for row in rows:
            by_item[(row["period_type"], row["item"])][row["status"]] += 1
        for key, counts in sorted(by_item.items()):
            print(f"@@ITEM {item['symbol']} {key[0]} {key[1]} {dict(counts)}")
        for row in rows:
            print(f"@@VALUE {item['symbol']} {row['period_type']} {row['item']} "
                  f"{row['period_end']} yahoo={row['yahoo_value']} "
                  f"second={row['stockanalysis_value']} "
                  f"-> {row['value']} {row['source']} {row['status']}")


if __name__ == "__main__":
    main(sys.argv[1:])
