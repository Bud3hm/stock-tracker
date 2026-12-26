"""
اسم الشركة وقطاعها وآخر سعر لشركات العينة وشركات الإنتاج. قراءة من Yahoo فقط، بلا قاعدة.

python tools/collect_profiles.py   الناتج: @@PROFILE {json} لكل شركة
"""

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests"), str(ROOT / "tools")]

from collect_universe import universe  # noqa: E402

PRODUCTION = """1111 1150 1211 1320 1810 1831 2082 2222 2282 2283 4002 4011 4015 4030 4163
4190 4210 4250 7010 7203 8010"""
AGENT = {"User-Agent": "Mozilla/5.0"}


def get(url, params):
    for attempt in range(4):
        response = requests.get(url, params=params, headers=AGENT, timeout=20)
        if response.status_code == 200:
            return response.json()
        time.sleep(2 * (attempt + 1))
    response.raise_for_status()


def profile(symbol):
    try:
        quotes = get("https://query1.finance.yahoo.com/v1/finance/search",
                     {"q": symbol, "quotesCount": 5, "newsCount": 0})["quotes"]
        found = next((q for q in quotes if q.get("symbol") == symbol), {})
        meta = get(f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}",
                   {"range": "5d", "interval": "1d"})["chart"]["result"][0]["meta"]
        return {"symbol": symbol, "name": found.get("longname") or found.get("shortname"),
                "sector": found.get("sector"), "industry": found.get("industry"),
                "price": meta["regularMarketPrice"], "time": meta["regularMarketTime"]}
    except Exception as error:
        return {"symbol": symbol, "error": f"{type(error).__name__}: {str(error)[:100]}"}


if __name__ == "__main__":
    symbols = [s for s, _ in universe()] + [f"{code}.SR" for code in PRODUCTION.split()]
    with ThreadPoolExecutor(4) as pool:
        for row in pool.map(profile, symbols):
            print("@@PROFILE " + json.dumps(row, ensure_ascii=False), flush=True)
