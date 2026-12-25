import pytest

from fair_value import discounted_cash, estimate, justified_book, trailing_sums, yearly

ENDS = [f"{y}-{e}" for y in range(2021, 2027) for e in ("03-31", "06-30", "09-30", "12-31")][:23]
LAST = ENDS[-1]


def flat(income=25.0, equity=1000.0, flow=20.0, revenue=200.0):
    return {"quarterlyNetIncome": dict.fromkeys(ENDS, income),
            "quarterlyStockholdersEquity": dict.fromkeys(ENDS, equity),
            "quarterlyFreeCashFlow": dict.fromkeys(ENDS, flow),
            "quarterlyTotalRevenue": dict.fromkeys(ENDS, revenue)}


def test_formulas_against_hand_calculation():
    # تدفق ثابت بلا نمو = قيمة سندٍ دائم: 100 ÷ 10%
    assert discounted_cash(100, 0, .10, 0) == pytest.approx(1000)
    # 1000 × (15% - 2.5%) ÷ (10% - 2.5%)
    assert justified_book(1000, .15, .025, .10) == pytest.approx(1666.67, abs=.01)


def test_years_do_not_overlap_and_gaps_stop_the_series():
    sums = trailing_sums({p: 1.0 for p in ENDS if p != "2024-06-30"})
    assert yearly(sums, LAST, 5) == [4.0, 4.0]


def test_scenarios_are_ordered_and_sensitivity_has_the_right_sign():
    values = estimate(flat(), "standard", 10, LAST, [10, 12, 14] * 10, []).values
    assert values["valuation_fair_low"] < values["valuation_fair_base"] < values["valuation_fair_high"]
    assert values["valuation_sensitivity_rate"] < 0 > values["valuation_sensitivity_growth"]


def test_bank_ignores_cash_flow():
    data = flat(income=37.5, flow=-500)
    result = estimate(data, "bank", 10, LAST, [], [1.6, 1.7, 1.8] * 10)
    # متوسط 1700 و1666.67 على 10 أسهم
    assert result.values["valuation_fair_base"] == pytest.approx(168.33, abs=.01)


@pytest.mark.parametrize("change, status", [
    ({"quarterlyNetIncome": dict.fromkeys(ENDS, -1.0)}, 2),
    ({"quarterlyStockholdersEquity": {}}, 3),
    ({"quarterlyFreeCashFlow": dict.fromkeys(ENDS, -5.0)}, 7),
    ({"quarterlyFreeCashFlow": dict.fromkeys(ENDS, 500.0)}, 9),
    ({"quarterlyNetIncome": {p: 25.0 if p < "2026" else 200.0 for p in ENDS}}, 4),
])
def test_out_of_validity_gives_a_reason_not_a_number(change, status):
    result = estimate({**flat(), **change}, "standard", 10, LAST, [10, 12, 14] * 10, [])
    assert result == (None, status)


def test_short_multiple_history_gives_no_range():
    assert estimate(flat(), "standard", 10, LAST, [10] * 5, []).values is None


def test_report_shows_range_or_reason(load):
    from fakes import FakeSupabase, FakeYahoo, stock
    report = load(FakeSupabase(), FakeYahoo())("daily_report")
    valid = {"valuation_fair_status": 0.0, "valuation_price": 9.0, "valuation_fair_low": 10.0,
             "valuation_fair_base": 12.0, "valuation_fair_high": 15.0,
             "valuation_sensitivity_rate": -12.0, "bank_q_cost_to_income": 30.4}
    text = "\n".join(
        report.valuation_lines([(stock(1, "1150.SR", "bank"), LAST, valid),
                                (stock(2, "4011.SR"), LAST, {"valuation_fair_status": 2.0})])
        + report.sector_lines([(stock(1, "1150.SR", "bank"), LAST, valid)]))
    assert "أقل من النطاق" in text and "بلا نطاق، خسارة" in text and "30.4%" in text
