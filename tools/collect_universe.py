"""
يجمع قوائم وأسعار شركات خارج عينة الإنتاج للقياس فقط (docs/SCORE_VALIDATION_PLAN.md).
لا يتصل بقاعدة الإنتاج. الناتج سطر مضغوط لكل شركة: @@CO رمز base64(zlib(json)).

python tools/collect_universe.py SHARD/COUNT
"""

import base64
import contextlib
import datetime
import io
import json
import os
import sys
import time
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests"), str(ROOT / "tools")]
os.environ.update(SUPABASE_URL="http://memory", SUPABASE_SECRET_KEY="memory")

import supabase  # noqa: E402

import statement_sources as src  # noqa: E402
from fakes import FakeSupabase, stock  # noqa: E402
from measure_score import adjusted_closes  # noqa: E402

BANKS = "1010 1020 1030 1050 1060 1080 1120 1140 1180"
INSURERS = """8012 8020 8030 8040 8050 8060 8070 8100 8120 8150 8160 8170 8180 8190 8200
8210 8230 8240 8250 8260 8270 8280 8300 8310 8311 8313"""
OTHERS = """1201 1202 1210 1212 1213 1214 1301 1302 1303 1304 1321 1322 1323 1820 1830 1832
1833 1834 1835 2001 2010 2020 2030 2040 2050 2060 2070 2080 2081 2083 2084 2090 2100 2110
2120 2130 2140 2150 2160 2170 2180 2190 2200 2210 2220 2223 2230 2240 2250 2270 2280 2281
2284 2285 2286 2287 2290 2300 2310 2320 2330 2340 2350 2360 2370 2380 2381 2382 3002 3003
3004 3005 3007 3008 3010 3020 3030 3040 3050 3060 3080 3090 3091 3092 4001 4003 4004 4005
4006 4007 4008 4009 4012 4013 4014 4016 4017 4020 4031 4040 4050 4051 4061 4070 4071 4072
4080 4082 4090 4100 4110 4130 4140 4141 4142 4143 4144 4150 4160 4161 4162 4164 4165 4170
4180 4191 4192 4193 4200 4220 4230 4240 4260 4261 4262 4263 4264 4270 4290 4291 4292 4300
4310 4320 4321 4322 4323 5110 6001 6002 6004 6010 6012 6013 6014 6015 6016 6020 6040 6050
6060 6070 6090 7020 7030 7040 7200 7201 7202 7204"""


def universe():
    groups = ((BANKS, "bank"), (INSURERS, "insurance"), (OTHERS, "standard"))
    return [(f"{code}.SR", model) for codes, model in groups for code in codes.split()]


def show_labels(symbol):
    """أسماء بنود صفحتي الميزانية والنسب، لاكتشاف ما لا نقرؤه."""

    for page in ("financials/balance-sheet/", "financials/ratios/"):
        src.PAGES["probe"] = page
        parser = src.TableParser()
        try:
            parser.feed(src.fetch_page(symbol, "probe", "3M"))
        except Exception as error:
            print(f"@@PROBE {symbol} {page} {error}")
            continue
        rows = [row[:4] for table in parser.tables for row in table if row]
        print(f"@@PROBE {symbol} {page} {json.dumps(rows, ensure_ascii=False)}")
        time.sleep(1)


def main(argument):
    shard, count = map(int, argument.split("/"))
    import financial_data

    chosen = universe()[shard::count]
    this_month = datetime.date.today().isoformat()[:7]
    if shard == 0:
        for symbol in ("1150.SR", "1120.SR", "8010.SR", "8210.SR"):
            show_labels(symbol)

    for symbol, model in chosen:
        db = FakeSupabase([stock(1, symbol, model)])
        financial_data.supabase = db
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                financial_data.process_stock(db.tables["stocks"][0])
            rows = [[r["metric"], r["period_end"], r["value"]]
                    for r in db.tables.get("financial_statements", [])]
            record = {"model": model, "rows": rows,
                      "prices": adjusted_closes(symbol, this_month)}
        except Exception as error:
            print(f"@@SKIP {symbol} {type(error).__name__}: {str(error)[:120]}", flush=True)
            continue
        packed = base64.b64encode(zlib.compress(json.dumps(record).encode(), 9)).decode()
        print(f"@@CO {symbol} {packed}", flush=True)


if __name__ == "__main__":
    supabase.create_client = lambda *_: FakeSupabase()
    main(sys.argv[1])
