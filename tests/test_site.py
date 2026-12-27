import json
import re
import sys
from datetime import date
from pathlib import Path

import pytest

from fakes import FakeSupabase, stock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from site_config import config  # noqa: E402

PERIOD = "2026-09-30"


def site_db():
    db = FakeSupabase([stock(1, "1150.SR", "bank"), stock(2, "4011.SR"), stock(3, "9999.SR")])
    values = {
        1: {"decision_score": 67.0, "valuation_price": 20.95, "valuation_fair_status": 0.0,
            "valuation_fair_low": 20.9, "valuation_fair_base": 23.6, "valuation_fair_high": 26.6,
            "bank_q_cost_to_income": 30.45},
        2: {"decision_score": 42.0, "valuation_price": 7.32, "valuation_fair_status": 2.0,
            "valuation_earnings_yield": -3.0}}
    db.tables["financial_metrics"] = [
        {"stock_id": s, "metric_name": n, "metric_value": v, "period_end": PERIOD}
        for s, metrics in values.items() for n, v in metrics.items()]
    db.tables["financial_statements"] = [
        {"stock_id": 1, "metric": "quarterlyNetIncome", "period_end": PERIOD, "value": 1.5e9}]
    db.tables["statement_checks"] = []
    db.tables["company_news"] = [
        {"stock_id": 1, "published_at": date.today().isoformat() + "T01:00:00", "title": "خبر",
         "source_url": url, "event_type": "dividend", "source_name": "x", "external_id": url}
        for url in ("https://example.com/a", "javascript:alert(1)")]
    return db


def test_snapshot_is_complete_and_safe(load):
    db = site_db()
    engine = load(db)("site_publish")
    engine.report.official_ratios = lambda symbol, period: (
        {"نسبة رسمية": 0.93} if (symbol, period) == ("1150.SR", PERIOD) else {})
    payload = engine.publish()
    saved = db.tables["site_snapshots"]
    assert len(saved) == 1 and saved[0]["snapshot_date"]
    json.dumps(payload, allow_nan=False)
    bank, loss, unknown = payload["companies"]
    assert bank["fair"]["low"] == 20.9 and bank["history"] == {
        "periods": [PERIOD[:7]], "items": {"net_income": {"values": [1.5e9], "marks": [None]}},
        "annual": []}
    assert bank["sector_metrics"] == [
        {"title": "التكلفة إلى الدخل", "value": 30.45},
        {"title": "نسبة رسمية", "value": 0.93}]
    assert loss["fair"] is None and loss["fair_reason"] == "خسارة"
    # بلا بيانات تبقى ظاهرة وناقصة، لا صفرًا
    assert unknown["symbol"] == "9999" and unknown["score"] is None
    assert sorted(str(n["url"]) for n in payload["news"]) == ["None", "https://example.com/a"]


def test_missing_table_does_not_fail_the_pipeline(load, capsys):
    engine = load(site_db())("site_publish")
    table = engine.report.supabase.table

    def broken(name):
        if name == "site_snapshots":
            raise RuntimeError("missing")
        return table(name)
    engine.report.supabase.table = broken
    assert engine.publish() is None
    assert "db/site_access.sql" in capsys.readouterr().out


def test_config_accepts_only_the_public_key():
    url = "https://abc.supabase.co"
    assert "sb_publishable_x" in config(url, "sb_publishable_x")
    assert config(url + "/ ", " sb_publishable_x\n") == config(url, "sb_publishable_x")
    for bad in ("sb_secret_x", "eyJhbGciOi.x.y", "", None):
        with pytest.raises(ValueError):
            config(url, bad)
    with pytest.raises(ValueError):
        config("https://evil.example", "sb_publishable_x")
    with pytest.raises(ValueError):
        config(url + "/path", "sb_publishable_x")


def test_page_cannot_inject_html_or_hold_a_key():
    script = (ROOT / "site/app.js").read_text(encoding="utf-8")
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(", script)
    page = (ROOT / "site/index.html").read_text(encoding="utf-8")
    assert "default-src 'none'" in page and "unsafe-inline" not in page
    assert 'PUBLISHABLE_KEY = ""' in (ROOT / "site/config.js").read_text(encoding="utf-8")
