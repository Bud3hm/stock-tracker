from datetime import date

import pytest

from fakes import FakeSupabase, FakeYahoo, stock

TODAY = date(2026, 12, 25)
QUARTERS = ["2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]


@pytest.fixture
def engine(load):
    return load(FakeSupabase([stock(1, "4190.SR")]), FakeYahoo())("valuation_engine")


def data(income=100.0, eps=1.0, equity=1000.0, annual_shares=100.0):
    return {
        "annualNetIncome": {"2025-12-31": 400.0},
        "annualDilutedEPS": {"2025-12-31": 400.0 / annual_shares},
        "quarterlyNetIncome": {p: income for p in QUARTERS},
        "quarterlyDilutedEPS": {p: eps for p in QUARTERS},
        "quarterlyStockholdersEquity": {p: equity for p in QUARTERS},
    }


def test_multiples(engine):
    values, period = engine.calculate_valuation(data(), 40.0, [], TODAY)
    assert period == "2026-09-30"
    assert values["valuation_pe"] == pytest.approx(10)
    assert values["valuation_pb"] == pytest.approx(4)
    assert values["valuation_pe_percentile"] is None


def test_loss_has_no_pe(engine):
    values, _ = engine.calculate_valuation(data(-100.0, -1.0, -5.0), 40.0, [], TODAY)
    assert values["valuation_pe"] is None and values["valuation_pb"] is None
    assert values["valuation_earnings_yield"] < 0


def test_capital_increase_after_year_end_uses_quarters(engine):
    assert engine.estimate_shares(data(eps=0.5)) == pytest.approx(200)
    assert engine.estimate_shares(data(eps=0.95)) == pytest.approx(100)


def test_missing_quarter_gives_nothing(engine):
    broken = data()
    del broken["quarterlyNetIncome"]["2026-06-30"]
    assert engine.calculate_valuation(broken, 40.0, [], TODAY) == (None, None)


def test_only_known_values_are_saved(engine):
    values, period = engine.calculate_valuation(data(-100.0, -1.0), 40.0, [], TODAY)
    engine.save_valuation(1, period, values)
    saved = engine.supabase.metrics(1, period)
    assert "valuation_pe" not in saved and saved["valuation_earnings_yield"] < 0


def test_published_shares_win_unless_they_contradict_earnings(engine):
    published = {**data(), "quarterlySharesOutstanding": {"2026-09-30": 104.0}}
    assert engine.estimate_shares(published) == 104
    published["quarterlySharesOutstanding"] = {"2026-09-30": 1040.0}
    assert engine.estimate_shares(published) == pytest.approx(100)


def test_perpetual_sukuk_do_not_belong_to_shareholders(engine):
    raw = {**data(), "quarterlySharesOutstanding": dict.fromkeys(QUARTERS, 100.0),
           "quarterlyBookValuePerShare": dict.fromkeys(QUARTERS, 7.0),
           "quarterlyPreferredDividends": {QUARTERS[-1]: -20.0}}
    values, _ = engine.calculate_valuation(
        engine.common_shareholders_view(raw), 40.0, [], TODAY)
    assert values["valuation_pb"] == pytest.approx(4000 / 700)
    assert values["valuation_pe"] == pytest.approx(4000 / 380)
    # بلا البنود الجديدة لا يتغير شيء
    assert engine.common_shareholders_view(data()) == data()
