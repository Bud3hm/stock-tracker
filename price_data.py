import os
import time
import requests
from datetime import datetime
from zoneinfo import ZoneInfo

from flask import Flask
from supabase import create_client

from common import finish_run


# ============================================================
# إعداد التطبيق
# ============================================================

app = Flask(__name__)


# ============================================================
# الإعدادات العامة
# ============================================================

# فارغ = كل الشركات المفعلة في جدول stocks
TICKER_SYMBOL = (
    os.environ.get("TICKER_SYMBOL")
    or ""
).strip()

REQUEST_RETRIES = 3

REQUEST_DELAY_BETWEEN_COMPANIES = 0.5

RIYADH_TZ = ZoneInfo(
    "Asia/Riyadh"
)

SUPABASE_URL = os.environ.get(
    "SUPABASE_URL"
)

SUPABASE_KEY = (
    os.environ.get("SUPABASE_SECRET_KEY")
    or os.environ.get("SUPABASE_KEY")
)

supabase = create_client(
    SUPABASE_URL,
    SUPABASE_KEY
)


# ============================================================
# الأسهم المطلوب رصدها
# ============================================================

def get_target_stocks():

    query = (
        supabase
        .table("stocks")
        .select("id,symbol")
    )

    if TICKER_SYMBOL:
        query = query.eq("symbol", TICKER_SYMBOL)
    else:
        query = query.eq("is_active", True)

    return query.order("id").execute().data or []


# ============================================================
# جلب بيانات السعر من Yahoo
# ============================================================

def get_stock_data(symbol):

    url = (
        "https://query1.finance.yahoo.com/"
        f"v8/finance/chart/{symbol}"
    )

    params = {
        "range": "1d",
        "interval": "1m",
        "includePrePost": "false"
    }

    headers = {
        "User-Agent": (
            "Mozilla/5.0 "
            "(Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 "
            "(KHTML, like Gecko) "
            "Chrome/131.0 Safari/537.36"
        )
    }

    # Yahoo يرجع أحيانًا 502/429 عابرة
    for attempt in range(1, REQUEST_RETRIES + 1):

        try:

            response = requests.get(
                url,
                params=params,
                headers=headers,
                timeout=10
            )

            response.raise_for_status()

            return response.json()

        except Exception as error:

            if attempt == REQUEST_RETRIES:
                raise

            print(
                f"🟠 {symbol} | محاولة {attempt}/{REQUEST_RETRIES} | "
                f"{type(error).__name__}: {error}",
                flush=True
            )

            time.sleep(attempt * 3)


# ============================================================
# ملخص يوم التداول
# ============================================================

def clean(values):

    return [
        value
        for value in values or []
        if value is not None
    ]


def build_price_record(stock_id, result, now_ksa):
    """
    يعيد سجل السعر، أو None إذا لا يوجد تداول اليوم
    (عطلة رسمية) أو لا يوجد سعر.

    open/high/low/volume لليوم كاملًا، وليست لآخر دقيقة.
    """

    meta = result.get("meta") or {}

    price = meta.get("regularMarketPrice")

    if price is None:
        return None

    market_time = meta.get("regularMarketTime")

    if market_time is not None:

        trading_day = datetime.fromtimestamp(
            market_time,
            RIYADH_TZ
        ).date()

        if trading_day != now_ksa.date():
            return None

    quotes = (
        (result.get("indicators") or {})
        .get("quote")
        or [{}]
    )[0]

    opens = clean(quotes.get("open"))
    highs = clean(quotes.get("high"))
    lows = clean(quotes.get("low"))
    volumes = clean(quotes.get("volume"))

    day_volume = meta.get("regularMarketVolume")

    if day_volume is None and volumes:
        day_volume = sum(volumes)

    previous_close = (
        meta.get("previousClose")
        or meta.get("chartPreviousClose")
    )

    change_value = None
    change_percent = None

    if previous_close:

        change_value = price - previous_close

        change_percent = (
            change_value
            / previous_close
        ) * 100

    return {
        "stock_id": stock_id,
        "captured_at": now_ksa.isoformat(),
        "price": price,
        "previous_close": previous_close,
        "change_value": change_value,
        "change_percent": change_percent,
        "open_price": opens[0] if opens else None,
        "high_price": (
            meta.get("regularMarketDayHigh")
            or (max(highs) if highs else None)
        ),
        "low_price": (
            meta.get("regularMarketDayLow")
            or (min(lows) if lows else None)
        ),
        "close_price": price,
        "volume": day_volume,
        "market_state": meta.get("marketState"),
        "source": "yahoo"
    }


# ============================================================
# رصد كل الأسهم وحفظها
# ============================================================

def capture_stock(stock, now_ksa):

    symbol = stock["symbol"]

    data = get_stock_data(symbol)

    result = (
        (data.get("chart") or {})
        .get("result")
    )

    if not result:
        raise ValueError("Yahoo لم يرجع بيانات")

    record = build_price_record(
        stock["id"],
        result[0],
        now_ksa
    )

    if record is None:

        print(
            f"⏭️ {symbol} | لا يوجد تداول اليوم",
            flush=True
        )

        return "skipped"

    (
        supabase
        .table("price_history")
        .insert(record)
        .execute()
    )

    change = record["change_percent"]

    print(
        f"💾 {symbol} | السعر={record['price']} | "
        f"التغير="
        f"{'N/A' if change is None else f'{change:+.2f}%'} | "
        f"الحجم={record['volume']}",
        flush=True
    )

    return "success"


def analyze_market_snapshot():

    now_ksa = datetime.now(
        RIYADH_TZ
    )

    stocks = get_target_stocks()

    print(
        f"📊 رصد الأسعار | {len(stocks)} شركة | "
        f"{now_ksa.strftime('%Y-%m-%d %H:%M:%S')} الرياض",
        flush=True
    )

    results = []

    for index, stock in enumerate(stocks):

        if index:
            time.sleep(REQUEST_DELAY_BETWEEN_COMPANIES)

        try:

            status = capture_stock(stock, now_ksa)

        except Exception as error:

            status = "error"

            print(
                f"🔴 {stock['symbol']} | "
                f"{type(error).__name__}: {error}",
                flush=True
            )

        results.append({
            "symbol": stock["symbol"],
            "status": status
        })

    finish_run("price_data", results)

    return results


# ============================================================
# صفحة Render الرئيسية
# ============================================================

@app.route("/")
def home():

    return (
        "Saudi Stock Monitor is running. "
        f"Stock: {TICKER_SYMBOL or 'ALL'}"
    )


# ============================================================
# تشغيل Flask فقط
# الجدولة مسؤولية GitHub Actions
# ============================================================

if __name__ == "__main__":

    port = int(
        os.environ.get(
            "PORT",
            10000
        )
    )

    print(
        f"🟢 تشغيل Flask على المنفذ "
        f"{port}",
        flush=True
    )

    app.run(
        host="0.0.0.0",
        port=port
    )
