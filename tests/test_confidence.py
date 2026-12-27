from datetime import date, datetime, timedelta, timezone

import pytest

import confidence as c
from fakes import FakeSupabase, stock

BANK = c.CORE_ITEMS["bank"]
QUARTERS = c.quarter_labels("2026-09-30", 8)


def check(period, item, status="confirmed", value=100e6, a=100e6, b=100e6):
    return {"period_type": "3M", "period_end": f"{period}-30", "item": item, "status": status,
            "value": value, "yahoo_value": a, "stockanalysis_value": b}


def test_verified_share_counts_missing_and_single_source_against():
    rows = [check(q, i) for q in QUARTERS for i in BANK]
    assert c.data_confidence(rows, "bank").verified == 100

    newest = [check(QUARTERS[0], i, "single", b=None) for i in BANK]
    trust = c.data_confidence(rows[len(BANK):] + newest, "bank")
    assert (trust.compared, trust.agreed) == (35, 35)
    assert trust.latest_verified == 0 and trust.verified == pytest.approx(87.5)

    trust = c.data_confidence(rows[:-len(BANK)], "bank")
    assert trust.missing == len(BANK) and trust.verified == pytest.approx(87.5)
    assert c.data_confidence([], "bank") is None


def test_official_number_needs_a_supporting_source():
    assert c.is_verified(check("2025-09", "NetIncome", "official", 61.4e6, 80e6, 61.4e6))
    assert not c.is_verified(check("2025-09", "NetIncome", "official", 61.4e6, 80e6, 81e6))
    assert not c.is_verified(check("2025-09", "NetIncome", "unresolved"))


def test_pair_accuracy():
    right = {i: (i, i) for i in range(12)}
    wrong = {i: (i, -i) for i in range(12)}
    assert c.pair_accuracy([right] * 5) == (100, 100, 100)
    assert c.pair_accuracy([right, wrong])[0] == 50
    # التساوي لا يحتسب صوابًا ولا خطأ
    assert c.pair_accuracy([{1: (99, 5), 2: (99, 1)}]) == (None, None, None)
    # عينة صغيرة: نسبة بلا مجال
    assert c.pair_accuracy([right])[1] is None


def test_tied_scores_do_not_pick_the_winner_by_later_return(load):
    load(FakeSupabase())
    from tools.measure_score import top_mean
    pairs = [(99, gain) for gain in range(10)]
    assert top_mean(pairs) == pytest.approx(4.5)
    assert top_mean([(90, 10), (80, 0), (80, 4), (80, 5), (80, 1), (80, 5), (1, 99)]) == (
        pytest.approx((10 + 4 * 3) / 5))


def forward_db(today):
    stamp = datetime.now(timezone.utc).isoformat()
    db = FakeSupabase([stock(i, f"{1000 + i}.SR") for i in range(1, 13)])
    db.tables["financial_metrics"] = [
        {"stock_id": i, "metric_name": name, "metric_value": value,
         "period_end": "2026-09-30", "calculated_at": stamp}
        for i in range(1, 13)
        for name, value in (("decision_score", i), ("valuation_price", 10.0),
                            ("valuation_shares_estimate", 1e6))]
    return db


def test_snapshot_is_never_rewritten_and_stale_price_is_skipped(load):
    today = datetime.now(timezone.utc).date()
    db = forward_db(today)
    old = [m for m in db.tables["financial_metrics"]
           if m["stock_id"] == 12 and m["metric_name"] == "valuation_price"][0]
    old["calculated_at"] = (today - timedelta(days=3)).isoformat()
    engine = load(db)("forward_test")
    engine.run_forward_test()
    assert len(db.tables["score_snapshots"]) == 11

    for row in db.tables["financial_metrics"]:
        if row["metric_name"] == "decision_score":
            row["metric_value"] = 77
    engine.run_forward_test()
    assert [r["decision_score"] for r in db.tables["score_snapshots"]] == list(range(1, 12))


def test_report_keeps_the_five_levels_apart(load):
    db = forward_db(date.today())
    db.tables["statement_checks"] = [
        {**check(q, i), "stock_id": 1} for q in QUARTERS for i in c.CORE_ITEMS["standard"]]
    text = load(db)("daily_report").run_daily_report()
    row = next(line for line in text.splitlines() if "(1001)" in line)
    assert row.count("100%") == 2
    assert "أرقام مؤكدة | 100%" in text and "تطابق المصدرين | 100%" in text
    assert "| التقييم | 0 من 12" in text and "| التوصية | غير معتمدة" in text
    assert "أول نتيجة بعد 90 يومًا" in text


@pytest.mark.parametrize("low, expected", [(47, "لم يثبت"), (51, "أفضل من الصدفة في قياس")])
def test_signal_claim_follows_the_interval(load, low, expected):
    report = load(FakeSupabase())("daily_report")
    evidence = {"horizons": {"3": {"accuracy": 54, "low": low, "high": 61,
                                   "dates": 19, "to": "2026-06-30"}}}
    assert expected in report.signal_text(evidence)[1]


def test_report_without_new_tables(load):
    db = forward_db(date.today())
    db.denied |= {("select", "decision_ledger"), ("select", "statement_checks"),
                  ("upsert", "score_snapshots")}
    get = load(db)
    assert get("forward_test").run_forward_test() is None
    text = get("daily_report").run_daily_report()
    assert "لم يبدأ" in text and "| البيانات | غير مقاس" in text


def test_third_source_confirms_only_the_exact_number_it_matched():
    row = check("2026-09", "NetIncome", "single", 45.39e6, None, 45.39e6)
    assert not c.is_verified(row)
    assert c.is_verified({**row, "third_value": 45.39e6})
    # عُدّل الرقم بعد المطابقة: يفقد التأكيد
    assert not c.is_verified({**row, "value": 50e6, "third_value": 45.39e6})
    assert not c.is_verified({**row, "value": None, "third_value": 45.39e6})


def test_third_source_file_is_clean_and_annual_rows_never_use_it():
    import csv
    with open(c.THIRD_SOURCE, encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len({(r["symbol"], r["period"], r["item"]) for r in rows}) == len(rows)
    assert all(r["kind"] in ("official", "argaam") and r["url"].startswith("https://") for r in rows)
    first = rows[0]
    got = c.with_third([{"period_type": kind, "item": first["item"], "period_end": first["period"] + "-30"}
                        for kind in ("3M", "12M")], first["symbol"] + ".SR")
    assert [r["third_value"] for r in got] == [float(first["value"]), None]


def test_official_ratios_count_only_while_recent():
    from datetime import date
    newest = date.fromisoformat(max(r["period_end"] for r in c.ratio_rows()))
    assert c.present("official", newest) and not c.present("official", date(newest.year + 1, 12, 31))
    assert c.present(True) is True and c.present(False) is False
