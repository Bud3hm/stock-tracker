"""يطبع الإغلاق الشهري المعدل بالتوزيعات وغير المعدل (قراءة فقط) للقياس. universe = شركات خارج العينة."""

import sys
import time

import requests

URL = "https://query1.finance.yahoo.com/v8/finance/chart/{}?range=6y&interval=1mo"


def main(symbols):
    for symbol in symbols:
        response = requests.get(
            URL.format(symbol), headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
        if response.status_code != 200:
            print(f"@@PRICE_ERROR {symbol} HTTP {response.status_code}")
            continue
        result = response.json()["chart"]["result"][0]
        closes = (result["indicators"].get("adjclose") or [{}])[0].get("adjclose") \
            or result["indicators"]["quote"][0]["close"]
        raw = result["indicators"]["quote"][0]["close"]
        for stamp, close, plain in zip(result["timestamp"], closes, raw):
            if close is not None:
                day = time.strftime("%Y-%m", time.gmtime(stamp + 3 * 3600))
                print(f"@@CLOSE {symbol} {day} {close:.4f} {plain or 0:.4f}")
        time.sleep(0.3)


if __name__ == "__main__":
    names = sys.argv[1:]
    if "universe" in names:
        from collect_universe import BANKS, INSURERS, OTHERS
        names.remove("universe")
        names += [f"{code}.SR" for code in f"{BANKS} {INSURERS} {OTHERS}".split()]
    main(names)
