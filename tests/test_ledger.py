import json
from datetime import datetime, timedelta, timezone

import pytest

from fakes import FakeSupabase, FakeYahoo, company
from test_pipeline import LATEST, STAGES, run_all


def monthly_closes(count=40, step=0.01):
    from closes import shift
    now = datetime.now(timezone.utc).strftime("%Y-%m")
    return {shift(now, i - count + 1): round(10 * (1 + step) ** i, 4) for i in range(count)}


def decided(load, monkeypatch, tmp_path):
    """السلسلة كاملة حتى القرار، بأسعار ثابتة."""

    db = run_all(load, {"1000.SR": company(1000, .05), "2000.SR": company(1000, -.05)})
    stamp = datetime.now(timezone.utc).isoformat()
    for row in db.tables["financial_metrics"]:
        row["calculated_at"] = stamp
    for i in (1, 2):
        for name, value in (("valuation_price", 20.0), ("valuation_shares_estimate", 1e6)):
            db.tables["financial_metrics"].append({
                "stock_id": i, "metric_name": name, "metric_value": value,
                "period_end": LATEST, "calculated_at": stamp})
    monkeypatch.setenv("RUN_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GITHUB_RUN_ID", "77")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    monkeypatch.setenv("GITHUB_SHA", "a" * 40)
    prices = monthly_closes()
    get = load(db, FakeYahoo({}))
    closes = get("closes")
    monkeypatch.setattr(closes, "fetch_prices", lambda *_: {"closes": prices, "traded": prices})
    get("outlook").run_outlook()
    get("advisor").run_advisor()
    # سعر Yahoo تغير بعد القرار: السجل يحفظ ما استُخدم لا الجديد
    monkeypatch.setattr(closes, "fetch_prices", lambda *_: {"closes": {"2020-01": 1.0}, "traded": {}})
    return db, get, prices


def test_decision_is_restored_from_the_ledger_alone(load, monkeypatch, tmp_path, capsys):
    db, get, prices = decided(load, monkeypatch, tmp_path)
    ledger = get("decision_ledger")
    assert ledger.record_run() is True
    assert "وأُعيد حساب 2 منها" in capsys.readouterr().out
    row = db.tables["decision_ledger"][0]
    assert (row["run_id"], row["code_version"]) == ("77-1", "a" * 40)
    assert row["record"]["closes"] == prices and row["record"]["level"]

    # تتغير القاعدة بعد القرار، ويبقى القرار قابلًا للاستعادة
    before = json.dumps(row)
    db.tables["financial_statements"].clear()
    db.tables["financial_metrics"].clear()
    rows, contents = ledger.read_run("77-1")
    assert [ledger.replay(r, contents) for r in rows] == [[], []]
    old = [{**r, "record": {k: v for k, v in r["record"].items() if k != "traded"}} for r in rows]
    assert [ledger.replay(r, contents) for r in old] == [[], []]
    assert json.dumps(db.tables["decision_ledger"][0]) == before

    # الدرجة نفسها تُعاد من القوائم المحفوظة وحدها
    stored = {}
    for _, metric, kind, period, value, source in json.loads(contents[row["statements_hash"]]):
        stored.setdefault((metric, kind, period), (value, source))
    fresh = FakeSupabase([s for s in db.tables["stocks"] if s["id"] == 1])
    fresh.tables["financial_statements"] = [
        {"stock_id": 1, "metric": m, "period_type": k, "period_end": p, "value": v, "source": s}
        for (m, k, p), (v, s) in stored.items()]
    again = load(fresh)
    for module, function in STAGES[1:11]:
        if not module.startswith(("bank_signal", "insurance_signal")):
            getattr(again(module), function)()
    assert fresh.metrics(1, LATEST)["decision_score"] == pytest.approx(
        row["record"]["values"]["decision_score"])


def test_changed_record_or_input_is_detected(load, monkeypatch, tmp_path):
    db, get, _ = decided(load, monkeypatch, tmp_path)
    ledger = get("decision_ledger")
    ledger.record_run()
    rows, contents = ledger.read_run("77-1")
    row = json.loads(json.dumps(rows[0]))
    row["record"]["values"]["advisor_points"] += 1
    assert "advisor_points" in ledger.replay(row, contents)[0]
    digest = rows[0]["statements_hash"]
    assert ledger.replay(rows[0], {**contents, digest: contents[digest] + " "}) == ["statements تغير"]


def test_each_run_keeps_its_own_record_and_inputs_are_shared(load, monkeypatch, tmp_path):
    db, get, _ = decided(load, monkeypatch, tmp_path)
    ledger = get("decision_ledger")
    ledger.record_run()
    first, size = json.dumps(db.tables["decision_ledger"][:2]), len(db.tables["decision_inputs"])
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "2")
    ledger.record_run()
    assert len(db.tables["decision_ledger"]) == 4 and len(db.tables["decision_inputs"]) == size
    assert json.dumps(db.tables["decision_ledger"][:2]) == first


def test_old_decision_is_not_recorded_as_today(load, monkeypatch, tmp_path, capsys):
    db, get, _ = decided(load, monkeypatch, tmp_path)
    for row in db.tables["financial_metrics"]:
        if row["stock_id"] == 2 and row["metric_name"].startswith("advisor_"):
            row["calculated_at"] = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    assert get("decision_ledger").record_run() is False
    assert "بلا قرار محدث اليوم: 2000.SR" in capsys.readouterr().out
    assert [r["record"]["level"] is None for r in db.tables["decision_ledger"]] == [False, True]


def test_missing_table_is_reported_not_hidden(load, monkeypatch, tmp_path, capsys):
    db, get, _ = decided(load, monkeypatch, tmp_path)
    db.denied.add(("insert", "decision_ledger"))
    assert get("decision_ledger").record_run() is False
    assert "db/decision_ledger.sql" in capsys.readouterr().out


# ---------- الاختبار الفعلي من السجل ----------

def ledger_day(day, price, closes, points=lambda i: i % 5 - 2, run="r"):
    return [{"run_id": f"{run}{day}", "stock_id": i, "decision_date": day,
             "recorded_at": f"{day}T{'09' if run == 'r' else '15'}:00:00+00:00",
             "record": {"stale": [], "closes": closes(i), "values": {
                 "valuation_price": price(i), "valuation_shares_estimate": 100.0,
                 "decision_score": float(i), "advisor_points": points(i)}}}
            for i in range(1, 13)]


def results(load, rows):
    db = FakeSupabase()
    db.tables["decision_ledger"] = rows
    return load(db)("forward_test").forward_results(), db


def test_forward_result_waits_and_uses_the_first_run_of_the_day(load):
    flat = lambda i: {"2026-11": 10.0}
    start = ledger_day("2026-12-27", lambda i: 10.0, flat)
    rerun = ledger_day("2026-12-27", lambda i: 99.0, flat, run="z")
    early, _ = results(load, start + ledger_day("2027-02-20", lambda i: 10.0 + i, flat))
    assert early["score"]["days"] == 2 and early["score"]["accuracy"] is None

    done, db = results(load, rerun + start + ledger_day("2027-03-28", lambda i: 10.0 + i, flat))
    assert (done["score"]["dates"], done["score"]["accuracy"]) == (1, 100)
    assert done["advice"]["entry"]["cases"] == 0            # قرار الدخول يُقاس بعد 6 أشهر
    db.denied.add(("select", "decision_ledger"))
    assert load(db)("forward_test").forward_results() == {"score": None, "advice": None}


def test_entry_decision_is_measured_after_six_months_with_dividends(load):
    # السعر ثابت للجميع، وشركات الدخول وحدها وزعت 10%: Yahoo يخفض أسعارها القديمة
    paid = lambda i: i % 5 - 2 >= 1
    rows = (ledger_day("2026-12-27", lambda i: 10.0, lambda i: {"2026-11": 10.0, "2026-12": 10.0})
            + ledger_day("2027-06-28", lambda i: 10.0,
                         lambda i: {"2026-11": 10.0 / 1.1 if paid(i) else 10.0, "2027-06": 10.0}))
    entry = results(load, rows)[0]["advice"]["entry"]
    assert entry == {"dates": 1, "cases": sum(map(paid, range(1, 13))), "beat": 100, "up": 100,
                     "mean": 10}


def test_capital_change_and_stale_decision_are_skipped(load):
    flat = lambda i: {"2026-11": 10.0}
    rows = (ledger_day("2026-12-27", lambda i: 10.0, flat)
            + ledger_day("2027-03-28", lambda i: 10.0 + i, flat))
    rows[12]["record"]["values"]["valuation_shares_estimate"] = 200.0
    rows[1]["record"]["stale"] = ["advisor_points"]
    engine = load(FakeSupabase())("forward_test")
    engine.supabase.tables["decision_ledger"] = rows
    group, = engine.matured_groups(engine.read_decisions()[2], 90, "score")
    assert not {1, 2} & set(group) and len(group) == 10

