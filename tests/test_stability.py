"""ربع نقدي استثنائي واحد لا يصنع مرشحًا، ونقطة التحول لا تتشبع."""

import pytest

from fakes import FakeSupabase, FakeYahoo, company, quarter_ends, stock


@pytest.fixture
def engines(load):
    bound = load(FakeSupabase(), FakeYahoo())
    return lambda name: bound(name)


def test_trailing_year_growth_ignores_quarter_timing(engines):
    fm = engines("financial_metrics")
    ends = quarter_ends(8)
    flows = [100, 0, 100, 0, 0, 100, 0, 100]        # نفس المجموع، توقيت مختلف
    data = {p: {"quarterlyOperatingCashFlow": v} for p, v in zip(ends, flows)}
    assert fm.trailing_year_growth(ends, data, 7, "quarterlyOperatingCashFlow") == 0
    assert fm.trailing_year_growth(ends[1:], data, 6, "quarterlyOperatingCashFlow") is None


def test_turning_score_keeps_order_at_the_extremes(engines):
    tp = engines("turning_point_engine")

    def score(points):
        signals = tp.new_signals()
        signals["momentum" if points > 0 else "deterioration"] = points
        return tp.calculate_turning_score(signals, 100, 100)

    values = [score(p) for p in (-80, -40, 0, 25, 80, 120)]
    assert values == sorted(values) and len(set(values)) == len(values)
    assert score(25) == pytest.approx(50)


def test_one_cash_spike_barely_moves_the_decision(load):
    def decision(spike):
        data = company(1e9, growth=0.02)
        last = quarter_ends()[-1]
        for metric in ("quarterlyOperatingCashFlow", "quarterlyFreeCashFlow"):
            data[metric][last] *= spike
        db = FakeSupabase([stock(1, "4190.SR")])
        bound = load(db, FakeYahoo({"4190.SR": data}))
        for module, run in (
            ("financial_data", "run_financial_pipeline"),
            ("financial_metrics", "run_metrics_pipeline"),
            ("scoring_engine", "run_scoring_engine"),
            ("signal_engine", "run_all_active_stocks"),
            ("turning_point_engine", "run_turning_point_engine"),
            ("data_quality_engine", "run_data_quality_engine"),
            ("decision_engine", "run_decision_engine"),
        ):
            getattr(bound(module), run)()
        return db.metrics(1, last)["decision_score"]

    # كان 24 نقطة عند قياس النقد بربع واحد
    assert abs(decision(1.5) - decision(1.0)) < 15
