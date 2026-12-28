"""
أفضل الشركات في كل قطاع حسب المستشار، من بيانات العينة. لا قاعدة ولا نشر.

python tools/sector_opportunities.py DIR PROFILES.log 2026-09-30
DIR سجلات collect_universe، وPROFILES سجل collect_profiles. القطاع بتصنيف Yahoo.
بيانات العينة لا تمر بتدقيق الإنتاج: القائمة للبحث، والقرار بعد إدخال الشركة في النظام.
"""

import json
import multiprocessing
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests"), str(ROOT / "tools")]

import advisor  # noqa: E402
import outlook  # noqa: E402
import profit_model  # noqa: E402
from fair_value import trailing_sums  # noqa: E402
from measure_universe import BATCH, load, score_batch  # noqa: E402


def latest_scores(companies, quarter):
    items, found = list(companies.items()), {}
    jobs = [(items[i:i + BATCH], [quarter]) for i in range(0, len(items), BATCH)]
    with multiprocessing.get_context("spawn").Pool(4) as pool:
        for result in pool.imap_unordered(score_batch, jobs):
            found.update(result[quarter])
    return found


def main(folder, profiles_file, quarter):
    profiles = {}
    for line in Path(profiles_file).read_text(encoding="utf-8").splitlines():
        if "@@PROFILE " in line:
            row = json.loads(line.split("@@PROFILE ", 1)[1])
            profiles[row["symbol"]] = row
    companies, table, trained = load(folder), outlook.load_table(), profit_model.load_model()
    scores, sectors, skipped = latest_scores(companies, quarter), defaultdict(list), []
    newest = max(p["time"] for p in profiles.values() if "time" in p)
    for symbol, company in companies.items():
        row = profiles.get(symbol, {})
        fresh = "time" in row and newest - row["time"] < timedelta(days=5).total_seconds()
        if not fresh or symbol not in scores:
            skipped.append(symbol)
            continue
        data = defaultdict(dict)
        for metric, period, value in company["rows"]:
            data[metric][period] = value
        month = datetime.fromtimestamp(row["time"], timezone.utc).isoformat()[:7]
        closes = {**company["prices"], month: row["price"]}
        total = advisor.points(advisor.signals(
            scores[symbol], table["score_limits"],
            outlook.next_profit(data, quarter[:7], closes, trained), closes,
            {**company["traded"], month: row["price"]},
            trailing_sums(data["quarterlyNetIncome"]), month))
        if total is None:
            skipped.append(symbol)
            continue
        sectors[row.get("sector") or "غير مصنف"].append(
            (total, round(scores[symbol]), symbol[:4], row["name"], company["model"], row["price"]))
    for sector, rows in sorted(sectors.items()):
        print(f"\n{sector} ({len(rows)})")
        for row in sorted(rows, reverse=True)[:3]:
            print("  ", advisor.level(row[0]), *row)
    print(f"\nبلا نتيجة: {skipped}")


if __name__ == "__main__":
    main(*sys.argv[1:4])
