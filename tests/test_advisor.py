import json
import shutil
import subprocess
from datetime import date
from pathlib import Path

import pytest

import advisor as a
from fakes import FakeSupabase, stock

ROOT = Path(__file__).resolve().parent.parent
MONTHS = [a.shift("2026-12", -i) for i in range(48)]


def test_points_need_score_and_trend():
    assert a.points({"score": 1, "profit": None, "trend": 1, "price": None}) == 2
    assert a.points({"score": None, "profit": 1, "trend": 1, "price": 1}) is None
    assert a.points({"score": 1, "profit": 1, "trend": None, "price": 1}) is None
    assert [a.level(p) for p in (4, 3, 2, 1, 0, -1, -2, -3)] == [
        "strong", "strong", "good", "good", "neutral", "weak", "weak", "bad"]


def test_trend_against_ten_months():
    flat = dict.fromkeys(MONTHS, 10.0)
    assert a.trend_signal(flat, "2026-12") == 0
    assert a.trend_signal({**flat, "2026-12": 12.0}, "2026-12") == 1
    assert a.trend_signal({**flat, "2026-12": 8.0}, "2026-12") == -1
    assert a.trend_signal({"2026-12": 8.0}, "2026-12") is None


def test_price_uses_only_published_income():
    flat = dict.fromkeys(MONTHS, 10.0)
    # ربع سبتمبر يُعلن في نوفمبر: قبله لا يُرى تضاعف الربح
    sums = {"2022-06-30": 1.0, "2026-09-30": 2.0}
    assert a.price_signal(flat, sums, "2026-10") == 0
    assert a.price_signal(flat, sums, "2026-11") == 1
    assert a.price_signal(flat, {"2022-06-30": -1.0}, "2026-12") == -1
    assert a.known_month("2025-12-31") == "2026-03"


def test_shipped_table_beats_market_beyond_chance():
    table = a.load_table()
    assert table["check"]["6"]["low"] > 0
    assert table["check"]["6"]["dates_better"] > table["check"]["6"]["dates"] / 2
    beat = [table["levels"][k]["6"]["beat"] for k in ("strong", "good", "neutral", "weak", "bad")]
    assert beat == sorted(beat, reverse=True)


def test_failure_clears_old_decision(monkeypatch):
    db = FakeSupabase([stock(1, "1111.SR")])
    db.tables["financial_metrics"] = [
        {"stock_id": 1, "metric_name": n, "metric_value": v, "period_end": "2026-09-30"}
        for n, v in (("decision_score", 90), ("advisor_points", 4))]
    db.tables["financial_statements"] = []

    def broken(*_):
        raise ValueError("stale")
    monkeypatch.setattr(a, "get_closes", broken)
    with pytest.raises(ValueError):
        a.analyze(db, db.tables["stocks"][0], (40, 70), date(2026, 12, 26))
    assert db.metrics(1, "2026-09-30")["advisor_points"] is None

    monkeypatch.setattr(a, "get_closes", lambda *_: {**dict.fromkeys(MONTHS, 10.0), "2026-12": 12.0})
    a.analyze(db, db.tables["stocks"][0], (40, 70), date(2026, 12, 26))
    assert db.metrics(1, "2026-09-30")["advisor_points"] == 2


def run_node(script):
    done = subprocess.run(["node", "--input-type=module", "-e", script],
                          capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_flip_prices_are_exact():
    closes = {**dict.fromkeys(MONTHS, 10.0), "2026-12": 9.0}
    for gap in (0.03, -0.03):
        price = a.trend_price(closes, "2026-12", gap)
        assert a.trend_gap({**closes, "2026-12": price}, "2026-12") == pytest.approx(gap)


@pytest.mark.skipif(not shutil.which("node"), reason="node غير متوفر")
def test_habits_are_counted_and_not_judged_early():
    script = f"""
    import {{ habits, habitLines }} from {json.dumps((ROOT / 'site/explain.js').as_uri())};
    const now = Date.parse("2026-12-26"), old = "2026-10-01", fresh = "2026-12-20";
    const e = (action, tone, date, more) => ({{ symbol: "1", price: 10, action, tone, date, gain: null, limit: 15, inside: false, ...more }});
    const rows = [e("buy", "buy", old), e("buy", "stop", old), e("exit", "stop", old, {{ inside: true }}),
      e("add", "wait", fresh, {{ gain: -5, inside: true }}), e("hold", "stop", fresh),
      e("hold", "stop", fresh, {{ gain: -20, inside: true }})];
    console.log(JSON.stringify({{ h: habits(rows, {{ 1: 12 }}, now), few: habitLines(habits(rows.slice(0, 2), {{ 1: 12 }}, now)) }}));
    """
    result = run_node(script)
    h = result["h"]
    assert (h["total"], h["agreed"], h["addedAtLoss"], h["heldPastLimit"]) == (6, 3, 1, 1)
    # السعر ارتفع: الشراء صواب والخروج خطأ. القرار الجديد لا يُحكم عليه
    assert h["withSystem"] == {"right": 1, "total": 2} and h["against"] == {"right": 1, "total": 1}
    assert len(result["few"]) == 2


@pytest.mark.skipif(not shutil.which("node"), reason="node غير متوفر")
def test_owner_decisions():
    """كل مستوى وكل نتيجة: لا زيادة عند الخسارة، ولا بقاء كامل بعد حد الخسارة."""

    script = f"""
    import {{ entry, holding, chance, tranches, LIMITS }} from {json.dumps((ROOT / 'site/advice.js').as_uri())};
    import fs from "node:fs";
    const e = JSON.parse(fs.readFileSync({json.dumps(str(a.TABLE_FILE))}));
    const out = [];
    for (const level of ["strong", "good", "neutral", "weak", "bad"]) for (const limit of LIMITS)
      for (const gain of [-60, -20, -15, -10, -1, 0, 5, 10, 50])
        out.push({{ level, limit, gain, ...holding(level, gain, limit, e) }});
    console.log(JSON.stringify({{ out, entry: entry("strong").title, weak: chance("weak", e), t: tranches(1000, 100), none: tranches(200, 100) }}));
    """
    result = run_node(script)
    assert result["entry"] == "ادخل تدريجيًا" and result["weak"] == 100 - a.load_table()["levels"]["weak"]["6"]["beat"]
    assert result["t"] == {"shares": 3, "amount": 300} and result["none"] is None
    for row in result["out"]:
        assert "undefined" not in row["plan"] and "NaN" not in row["plan"]
        if row["gain"] < 0:
            assert row["tone"] != "buy"
        if row["gain"] <= -row["limit"] or row["level"] == "bad":
            assert row["tone"] == "stop"
        if row["tone"] == "buy":
            assert row["level"] in ("strong", "good")


def test_advice_is_checked_against_what_happened(load):
    def snapshot(day, prices, points):
        return {"snapshot_date": day, "payload": {"companies": [
            {"symbol": str(i), "price": prices(i), "shares": 100.0,
             "advice": None if i == 0 else {"points": points(i)}} for i in range(13)]}}
    db = FakeSupabase()
    db.tables["site_snapshots"] = [
        snapshot("2026-12-27", lambda i: 10.0, lambda i: i % 5 - 2),
        snapshot("2027-03-28", lambda i: 10.0 + i % 5, lambda i: 0)]
    engine = load(db)("forward_test")
    result = engine.advice_summary()
    assert (result["days"], result["dates"], result["accuracy"]) == (2, 1, 100)

    db.tables["site_snapshots"].pop()
    assert engine.advice_summary()["accuracy"] is None      # لا نتيجة قبل 90 يومًا
    db.denied.add(("select", "site_snapshots"))
    assert engine.advice_summary() is None
