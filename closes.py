"""إغلاق شهري معدل من Yahoo، وحساب الأشهر. مشترك بين التوقع والمستشار وسجل القرارات."""

import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{}?range=5y&interval=1mo"
STALE_DAYS = 15


def shift(month, count):
    index = int(month[:4]) * 12 + int(month[5:7]) - 1 + count
    return f"{index // 12}-{index % 12 + 1:02d}"


def known_month(period_end):
    """أول شهر تكون فيه قوائم الربع معلنة: بعد شهرين، و3 للربع الرابع."""

    return shift(period_end[:7], 3 if period_end[5:7] == "12" else 2)


def get_closes(symbol, today):
    """
    مراحل التشغيل الواحد تقرأ النسخة نفسها من RUN_DATA_DIR، فيُسجل السعر الذي بُني عليه
    القرار فعلًا لا سعر جُلب بعده. بلا المتغير يُجلب من Yahoo مباشرة.
    """

    folder = os.environ.get("RUN_DATA_DIR")
    if not folder:
        return fetch_closes(symbol, today)
    saved = Path(folder) / f"{symbol}-{today.isoformat()}.json"
    if not saved.exists():
        closes = fetch_closes(symbol, today)
        saved.parent.mkdir(parents=True, exist_ok=True)
        saved.write_text(json.dumps(closes), encoding="utf-8")
    return json.loads(saved.read_text(encoding="utf-8"))


def fetch_closes(symbol, today):
    """إغلاق شهري معدل بالتوزيعات، كما في القياس. الشهر الحالي هو آخر سعر."""

    for attempt in range(3):
        response = requests.get(
            CHART_URL.format(symbol), headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
        if response.status_code == 200:
            break
        time.sleep(2 * (attempt + 1))
    response.raise_for_status()
    result = response.json()["chart"]["result"][0]
    if result["meta"].get("symbol", symbol) != symbol:
        raise ValueError(f"Yahoo أعاد رمزًا آخر: {result['meta']['symbol']}")

    def day(stamp):
        return datetime.fromtimestamp(stamp + 3 * 3600, timezone.utc).date()

    if today - day(result["meta"]["regularMarketTime"]) > timedelta(days=STALE_DAYS):
        raise ValueError("آخر سعر قديم")
    closes = result["indicators"]["adjclose"][0]["adjclose"]
    return {day(s).isoformat()[:7]: c for s, c in zip(result["timestamp"], closes) if c}
