"""السلسلة كاملة من Yahoo حتى التدقيق النهائي، على بيانات معروفة النتيجة."""

import pytest

import fakes
from fakes import FakeSupabase, FakeYahoo, company, quarter_ends, stock

STAGES = [
    ("financial_data", "run_financial_pipeline"),
    ("financial_metrics", "run_metrics_pipeline"),
    ("bank_metrics", "run_bank_metrics"),
    ("insurance_metrics", "run_insurance_metrics"),
    ("scoring_engine", "run_scoring_engine"),
    ("signal_engine", "run_all_active_stocks"),
    ("bank_signal_engine", "run_all_active_banks"),
    ("insurance_signal_engine", "run_all_active_insurance"),
    ("turning_point_engine", "run_turning_point_engine"),
    ("data_quality_engine", "run_data_quality_engine"),
    ("decision_engine", "run_decision_engine"),
    ("validation_engine", "run_validation_engine"),
    ("system_audit_engine", "run_system_audit"),
]

QUARTERS = quarter_ends(count=10)
LATEST = QUARTERS[-1]
# الربع QUARTERS[-3] مفقود بالكامل
BEFORE_GAP, AFTER_GAP = QUARTERS[-4], QUARTERS[-2]
GAP_QUARTERS = [q for q in QUARTERS if q != QUARTERS[-3]]


def run_all(load, companies, models=()):
    models = dict(models)
    db = FakeSupabase([
        stock(i, symbol, models.get(symbol, "standard"))
        for i, symbol in enumerate(companies, start=1)
    ])
    get = load(db, FakeYahoo(companies))
    for module, function in STAGES:
        engine = get(module)
        if models or not module.startswith(("bank_signal", "insurance_signal")):
            getattr(engine, function)()
    return db


def test_full_pipeline_all_models(load, capsys):
    db = run_all(
        load,
        {"1000.SR": company(1000, .05), "4000.SR": company(1000, .04),
         "5000.SR": company(1000, .04)},
        {"4000.SR": "bank", "5000.SR": "insurance"},
    )
    for stock_id in (1, 2, 3):
        assert db.metrics(stock_id, LATEST)["decision_score"] > 70
    healthy = db.metrics(1, LATEST)
    assert healthy["q_revenue_growth_qoq"] == pytest.approx(5)
    assert healthy["q_revenue_growth_yoy"] == pytest.approx((1.05 ** 4 - 1) * 100)
    assert healthy["q_net_margin"] == pytest.approx(15)
    assert healthy["ttm_revenue"] == pytest.approx(
        sum(1000 * 1.05 ** i for i in range(4, 8))
    )
    assert "SYSTEM AUDIT RESULT" in capsys.readouterr().out


def test_losing_company_is_not_rewarded(load):
    """قبل الإصلاح: خسارة + حرق نقد + حقوق سالبة = 72.98 STRONG_WATCH."""
    db = run_all(load, {
        "2000.SR": company(1000, -.05, margin=-.2, ocf_ratio=-1.5, equity=-300.0),
    })
    m = db.metrics(1, LATEST)
    assert m["q_cash_conversion"] == 0
    assert m["ttm_cash_conversion"] == 0
    assert m["q_roe"] is None
    assert m["decision_score"] < 60


def test_missing_quarter_is_not_bridged(load):
    db = run_all(load, {"3000.SR": company(1000, .05, quarters=GAP_QUARTERS)})
    after_gap = db.metrics(1, AFTER_GAP)
    assert after_gap["q_revenue_growth_qoq"] is None
    assert after_gap["ttm_revenue"] is None
    assert after_gap["q_revenue_growth_yoy"] is not None


def test_more_than_1000_metric_rows(load, monkeypatch):
    """PostgREST يقطع عند 1000 صف: القرار يجب ألا يتأثر بذلك."""
    data = {"1000.SR": company(1000, .02, quarters=quarter_ends(count=16))}
    capped = run_all(load, data)
    assert len(capped.tables["financial_metrics"]) > 1000

    monkeypatch.setattr(fakes, "POSTGREST_MAX_ROWS", 10 ** 6)
    unlimited = run_all(load, data)
    assert capped.metrics(1, LATEST) == unlimited.metrics(1, LATEST)


def test_stale_metric_is_cleared(load):
    db = FakeSupabase([stock(1, "1000.SR")])
    metrics = load(db)("financial_metrics")
    metrics.save_metrics(1, LATEST, {"q_roe": 40.0, "q_roa": 5.0})
    metrics.save_metrics(1, LATEST, {"q_roe": None, "q_roa": 6.0})
    assert db.metrics(1, LATEST) == {"q_roe": None, "q_roa": 6.0}


def test_yahoo_outage_fails_the_run(load):
    db = FakeSupabase([stock(1, "1000.SR"), stock(2, "1001.SR")])
    yahoo = FakeYahoo()
    yahoo.failing, yahoo.status = {"1000.SR", "1001.SR"}, 429
    with pytest.raises(SystemExit):
        load(db, yahoo)("financial_data").run_financial_pipeline()


def test_one_failing_company_only_warns(load, capsys):
    symbols = ["1000.SR", "1001.SR", "1002.SR"]
    yahoo = FakeYahoo({s: company(1000) for s in symbols})
    yahoo.failing = {"1001.SR"}
    db = FakeSupabase([stock(i, s) for i, s in enumerate(symbols)])
    load(db, yahoo)("financial_data").run_financial_pipeline()
    assert "::warning::financial_data: فشل 1/3: 1001.SR" in capsys.readouterr().out


def decision_inputs(**changes):
    # القيم الحقيقية لـ 4011.SR من تشغيل 2026-10-21
    return {
        "opportunity": 67.41, "risk": 34.12, "turning_engine": 100.0,
        "turning_state_code": 7.0, "quality": 82.0, "balance": 64.25,
        "data_quality": 91.0, "freshness": 80.0, "coverage": 100.0,
        "history_quality": 90.0, "continuity": 100.0, "confidence": 100.0,
        "market_lag_days": 0.0, **changes,
    }


@pytest.mark.parametrize("state,expected", [(7.0, "TOP_CANDIDATE"), (2.0, "STRONG_WATCH")])
def test_deteriorating_company_is_not_top_candidate(load, state, expected):
    decision = load(FakeSupabase())("decision_engine")
    scores = decision_inputs(turning_state_code=state)
    value, reliability, _ = decision.calculate_decision_score(scores, 92.0, 50.0)
    assert decision.classify_decision(value, scores, 92.0, reliability)[0] == expected


def test_audit_flags_decision_against_turning_state(load):
    audit = load(FakeSupabase())("system_audit_engine")
    findings = audit.audit_decision_logic(
        {LATEST: {"decision_score": 85.0, "turning_engine_state_code": 2.0}}, LATEST
    )
    assert [f["code"] for f in findings] == ["DECISION_TURNING_STATE_CONFLICT"]


def test_backtest_skips_gaps(load, capsys):
    db = run_all(load, {"3000.SR": company(1000, .05, quarters=GAP_QUARTERS)})
    get = load(db)
    get("backtest_engine").run_backtest(1)
    out = capsys.readouterr().out.split("BACKTEST ENGINE")[1]
    assert f"Base Quarter: {BEFORE_GAP}\n🔮 Future Quarter: {AFTER_GAP}" not in out
