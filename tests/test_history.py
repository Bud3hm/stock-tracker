from datetime import datetime, timezone

import pytest

import quarter_history as h
from fakes import FakeSupabase, stock

LABELS = ["2024-03", "2024-06", "2024-09", "2024-12", "2025-03"]


def quarter(label, value, metric="NetIncome"):
    return {"stock_id": 1, "metric": f"quarterly{metric}", "period_end": f"{label}-30", "value": value}


def check(label, value, status="single", yahoo=None, second=None, period="3M", item="NetIncome"):
    return {"stock_id": 1, "item": item, "period_end": f"{label}-30", "period_type": period,
            "value": value, "status": status, "yahoo_value": yahoo, "stockanalysis_value": second}


def test_each_number_carries_its_source_state():
    rows = [quarter(label, 1e8) for label in LABELS]
    checks = [check("2024-03", 1e8, second=1e8),
              check("2024-06", 1e8, "confirmed", 1e8, 1e8),
              check("2024-09", 1e8, "unresolved", 1e8, 2e8),
              check("2024-12", 3e8, "confirmed", 3e8, 3e8)]   # المخزن يخالف المفحوص
    found = h.build_history(rows, checks)
    assert found["items"]["net_income"]["marks"] == ["s", "c", "d", None, None]


def test_missing_quarter_stays_empty_and_blocks_the_year():
    rows = [quarter(label, 1e8) for label in LABELS if label != "2024-06"]
    found = h.build_history(rows, [check("2024-12", 3e8, yahoo=3e8, period="12M")])
    assert found["periods"] == LABELS
    assert found["items"]["net_income"]["values"] == [1e8, None, 1e8, 1e8, 1e8]
    assert found["annual"] == []


def test_quarter_ruled_a_gap_hides_the_leftover_stored_number():
    rows = [quarter(label, 1e8) for label in LABELS]
    found = h.build_history(rows, [check("2024-06", None, "gap", second=1e8)])
    assert found["items"]["net_income"]["values"] == [1e8, None, 1e8, 1e8, 1e8]


@pytest.mark.parametrize("annual, ok, gap", [(4.02e8, True, -0.5), (3.6e8, False, 11.1)])
def test_quarters_are_summed_against_yahoo_year(annual, ok, gap):
    rows = [quarter(label, 1e8) for label in LABELS]
    # السنوي من المصدر الثاني وحده لا يُستخدم: ليس مصدرًا مستقلًا عن أرباعه
    checks = [check("2024-12", annual, yahoo=annual, period="12M"),
              check("2025-03", 9e8, second=9e8, period="12M")]
    [year] = h.build_history(rows, checks)["annual"]
    assert (year["year"], year["ok"], year["gap"]) == ("2024-12", ok, gap)


def test_unreadable_checks_are_not_reported_as_passed(load, capsys):
    db = FakeSupabase([stock(1, "1150.SR")])
    db.tables["financial_statements"] = [quarter("2024-03", 1e8)]
    db.denied.add(("select", "statement_checks"))
    found = h.read_history(db, 1, "4190.SR")
    assert found["annual"] is None and found["items"]["net_income"]["marks"] == [None]
    assert "statement_checks" in capsys.readouterr().out


def test_report_lists_mismatch_and_price_date(load):
    report = load(FakeSupabase([stock(1, "1150.SR")]))("daily_report")
    history = h.build_history([quarter(label, 1e8) for label in LABELS],
                              [check("2024-12", 3.6e8, yahoo=3.6e8, period="12M")])
    text = report.build_report(
        [(stock(1, "1150.SR"), "2025-03-30", {"decision_score": 50.0, "valuation_price_date": 20261224.0})],
        [], datetime(2026, 12, 26, tzinfo=timezone.utc), histories={1: history})
    assert "طابق الرقم السنوي في 0 من 1" in text and "| 400.0 | 360.0 | 11.1% |" in text
    assert "تاريخ الأسعار: **2026-12-24**" in text
    assert report.price_day({}) is None


def test_daily_run_includes_the_annual_check(load, capsys):
    db = FakeSupabase([stock(1, "1150.SR")])
    db.tables["financial_statements"] = [quarter(label, 1e8) for label in LABELS]
    db.tables["statement_checks"] = [check("2024-12", 4e8, yahoo=4e8, period="12M")]
    text = load(db)("daily_report").run_daily_report()
    assert "طابق الرقم السنوي في 1 من 1" in text
    assert "::warning::تعذر فحص" not in capsys.readouterr().out
