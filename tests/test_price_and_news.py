from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from fakes import FakeSupabase, FakeYahoo, stock

RIYADH = ZoneInfo("Asia/Riyadh")


def chart(price=49.0, when=None, **meta):
    when = when or datetime.now(RIYADH)
    return {
        "meta": {"regularMarketPrice": price, "previousClose": 48.5,
                 "regularMarketTime": int(when.timestamp()), **meta},
        "timestamp": [1, 2, 3],
        "indicators": {"quote": [{
            "open": [48.6, None, 49.0], "high": [48.9, 49.4, 49.0],
            "low": [48.2, 48.8, 49.0], "close": [48.8, 49.2, 49.0],
            "volume": [1000, 500, 0],
        }]},
    }


def test_prices_all_active_stocks_with_day_values(load):
    db = FakeSupabase([stock(1, "2283.SR"), stock(2, "2222.SR"),
                       stock(3, "4340.SR", active=False)])
    yahoo = FakeYahoo(charts={"2283.SR": chart(), "2222.SR": chart(27.0)})
    load(db, yahoo)("price_data").analyze_market_snapshot()
    rows = db.tables["price_history"]
    assert [r["stock_id"] for r in rows] == [1, 2]
    row = rows[0]
    # قبل الإصلاح كانت قيم آخر دقيقة فقط: volume=0 وhigh=low=49
    assert (row["open_price"], row["high_price"], row["low_price"], row["volume"]) == (
        48.6, 49.4, 48.2, 1500)
    assert row["change_percent"] == pytest.approx(1.0309, abs=1e-3)


def test_holiday_price_is_not_saved_again(load):
    old = datetime.now(RIYADH) - timedelta(days=3)
    db = FakeSupabase([stock(1, "2283.SR")])
    load(db, FakeYahoo(charts={"2283.SR": chart(when=old)}))(
        "price_data").analyze_market_snapshot()
    assert not db.tables.get("price_history")


def test_price_failure_is_reported(load):
    db = FakeSupabase([stock(1, "2283.SR")])
    yahoo = FakeYahoo()
    yahoo.failing = {"2283.SR"}
    with pytest.raises(SystemExit):
        load(db, yahoo)("price_data").analyze_market_snapshot()


def test_news_matches_whole_words(load):
    news = load(FakeSupabase())("news_data")
    elm, item = stock(1, "7203.SR"), lambda title: {"title": title}
    assert news.alias_match_score(elm, item("New helmet rules announced")) == 0
    assert news.alias_match_score(elm, item("Elm wins contract")) > 0
    assert news.classify_event("Refinery output rises") is None
    assert news.classify_event("Aramco declares dividends")["event_type"] == "dividend"


def test_same_saudi_event_is_deduplicated(load):
    adapter = load(FakeSupabase())("saudi_news_adapter")
    seera = next(c for c in adapter.TEST_COMPANIES if c["symbol"] == "1810.SR")
    now = datetime.now(timezone.utc)

    def entry(title, hours):
        item = {"title": title, "published_at": (now - timedelta(hours=hours)).isoformat()}
        return {"item": item, "decision": adapter.material_filter(seera, item)}

    unique, duplicates = adapter.cluster_accepted_events(seera, [
        entry("Seera signed contract with Riyadh Air for tickets", 1),
        entry("Seera Group signed contract with Riyadh Air tickets", 5),
    ])
    assert (len(unique), len(duplicates)) == (1, 1)
