"""إغلاق شهري معدل من Yahoo، وحساب الأشهر. مشترك بين التوقع والمستشار."""

import time
from datetime import datetime, timedelta, timezone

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
