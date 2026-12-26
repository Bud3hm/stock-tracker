from datetime import date

import pytest

import outlook as o
import profit_model
from fakes import FakeSupabase, stock

LABELS = [o.shift_quarter("2026-09", -i) for i in range(7, -1, -1)]
TABLE = {"score_limits": [40, 70], "profit": {"1": {"2/1": 72}, "2": {"2/1": 66}},
         "price": {"3": {}, "6": {"standard/2": [-10, -5, 10]}, "12": {}}}


def data(revenue, income):
    return {"quarterlyTotalRevenue": {f"{p}-30": v for p, v in zip(LABELS, revenue)},
            "quarterlyNetIncome": {f"{p}-30": v for p, v in zip(LABELS, income)}}


def test_quarters_are_read_against_last_year():
    # دخل وربح وهامش أعلى = جيد، ضمن 3% = متساوٍ، ربح وهامش أقل = سيئ
    found = o.states(data([100] * 4 + [110, 101, 110, 90], [10] * 4 + [12, 10.1, 8, 5]), "2026-09")
    assert found == [-1, -1, 0, 1]
    assert o.pattern(found) == "-1/-1" and o.pattern([1, 1, 1, 1]) == "2/1"


def test_loss_shrinking_is_improvement():
    series = dict(zip(LABELS, [100] * 8)), dict(zip(LABELS, [-10] * 4 + [-5] * 4))
    assert o.quarter_state(*series, "2026-09") == 1


def test_scenarios_in_numbers():
    values = o.outlook(data([100] * 4 + [120] * 4, [10] * 4 + [15] * 4), "2026-09",
                       "standard", 90, 20.0, TABLE, 72)
    assert values["outlook_profit_1"] == 72 and values["outlook_profit_2"] == 66 and o.stance(72) == "متفائل"
    assert [values[f"outlook_price_6_{k}"] for k in ("low", "mid", "high")] == [18, 19, 22]
    assert values["outlook_price_12_mid"] is None


def test_missing_quarter_gives_no_percentage():
    broken = data([100] * 8, [10] * 8)
    del broken["quarterlyNetIncome"]["2025-12-30"]
    values = o.outlook(broken, "2026-09", "standard", 90, 20.0, TABLE)
    assert values["outlook_profit_2"] is None and values["outlook_quarter_1"] is None
    assert o.next_profit(broken, "2026-09", {"2026-12": 10.0}, profit_model.load_model()) is None
    assert o.stance(None) is None


@pytest.mark.parametrize("percent, name", [(65, "متفائل"), (64, "متحفظ"), (45, "متحفظ"), (44, "سلبي")])
def test_stance_follows_the_constitution(percent, name):
    assert o.stance(percent) == name


def test_shipped_table_is_calibrated():
    table = o.load_table()
    for row in table["check"]["profit"]["1"]["calibration"]:
        assert abs(row["said"] - row["happened"]) <= 7 and row["cases"] >= 100
    assert abs(table["check"]["price"]["6"]["inside"] - 50) <= 5
    for groups in table["price"].values():
        assert all(low < mid < high for low, mid, high in groups.values())


def test_profit_model_reads_the_base_quarter():
    trained = profit_model.load_model()
    assert trained["features"] == list(profit_model.FEATURES)
    closes = {"2026-12": 10.0, "2026-06": 10.0}

    def percent(income):
        return o.next_profit(data([100] * 8, income), "2026-09", closes, trained)
    # الربع القادم يُقارن بديسمبر 2025 (الخامس في القائمة)
    easy, hard = percent([10, 10, 10, 10, 2, 10, 10, 12]), percent([10, 10, 10, 10, 30, 10, 10, 2])
    assert easy > profit_model.SURE_UP and hard < profit_model.SURE_DOWN
    assert o.next_profit(data([100] * 8, [10] * 8), "2026-09", None, trained) is None


def test_shipped_profit_model_passed_its_final_test():
    check = profit_model.load_model()["check"]
    assert check["sure_right"] >= 75 and check["sure_cases"] / check["cases"] >= 0.2
    for row in (check["calibration"][0], check["calibration"][-1]):
        assert abs(row["said"] - row["happened"]) <= 7


def test_engine_saves_and_clears(load, monkeypatch):
    monkeypatch.setattr(o, "get_closes", lambda *_: {"2026-12": 20.0})
    db = FakeSupabase([stock(1, "1111.SR")])
    db.tables["financial_metrics"] = [
        {"stock_id": 1, "metric_name": n, "metric_value": v, "period_end": "2026-09-30"}
        for n, v in (("decision_score", 90), ("valuation_price", 20), ("outlook_profit_1", 99))]
    db.tables["financial_statements"] = []
    assert o.analyze(db, db.tables["stocks"][0], TABLE, profit_model.load_model(), date(2026, 12, 26)) == "success"
    saved = db.metrics(1, "2026-09-30")
    assert saved["outlook_profit_1"] is None and saved["outlook_price_6_high"] == pytest.approx(22)
