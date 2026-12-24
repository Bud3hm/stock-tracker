from datetime import date

import pytest

import statement_reconciler as rec
import statement_sources as src
from fakes import FakeSupabase, FakeYahoo, HttpResponse, company, quarter_ends, stock

Q = ["2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]


def page(rows, header=("Period Ending", "Sep '26 Sep 30, 2026", "Jun '26 Jun 30, 2026"),
         top=("Fiscal Quarter", "Q3 2026", "Q2 2026"), unit="Financials in millions SAR"):
    def tr(cells):
        return "<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>"
    return f"<p>{unit}</p><table>{tr(top)}{tr(header)}{''.join(map(tr, rows))}</table>"


def series(item, values, period_type="3M"):
    return {(period_type, p, item): v for p, v in zip(Q, values)}


def decide(yahoo, second=None, official=None):
    y, dy = rec.derive_missing(yahoo)
    s, ds = rec.derive_missing(second or {})
    out = rec.reconcile({"yahoo": y, "stockanalysis": s, "official": official or {}},
                        {"yahoo": dy, "stockanalysis": ds})
    return {(d["period_end"], d["item"]): d for d in out if d["period_type"] == "3M"}


# ---------------------------------------------------------------- القراءة

def test_page_units_definitions_and_labels():
    values = src.parse_statement(page([
        ["Revenue", "949.87", "930.15"], ["Revenue Growth (YoY)", "20.28%", "23.14%"],
        ["Net Income", "45.39", "(5.5)"], ["Net Income to Common", "1", "2"],
        ["EPS (Diluted)", "0.08", "-"],
        ["Shareholders' Equity", "1,000", "900"], ["Minority Interest", "40", "-"],
    ]), "3M")
    at = lambda item, p="2026-09-30": values.get(("3M", p, item))
    assert at("TotalRevenue") == pytest.approx(949.87e6)
    assert at("NetIncome") == pytest.approx(45.39e6)
    assert at("NetIncome", "2026-06-30") == pytest.approx(-5.5e6)
    assert at("DilutedEPS") == 0.08
    assert at("StockholdersEquity") == pytest.approx(960e6)
    assert at("StockholdersEquity", "2026-06-30") == pytest.approx(900e6)


def test_ttm_column_is_not_a_fiscal_year():
    values = src.parse_statement(page(
        [["Revenue", "4000", "3112"]], top=("Fiscal Year", "TTM", "FY 2025"),
        header=("Period Ending", "Sep '26 Sep 30, 2026", "Dec '25 Dec 31, 2025")), "12M")
    assert values == {("12M", "2025-12-31", "TotalRevenue"): 3112e6}


@pytest.mark.parametrize("text", ["Sep 30, 2026", "Sep '26", "Sep 2026",
                                  "Sep 30, 2026 Sep '26"])
def test_period_formats(text):
    assert src.parse_period(text) == "2026-09-30"


def test_unknown_unit_is_rejected():
    with pytest.raises(ValueError):
        src.parse_statement(page([["Revenue", "1", "2"]], unit="Financials"), "3M")


def test_official_rows_need_a_link(tmp_path):
    path = tmp_path / "o.csv"
    path.write_text("symbol,period_type,period_end,item,value,url\n"
                    "1831.SR,3M,2026-09-30,NetIncome,45390000,\n")
    with pytest.raises(ValueError):
        src.load_official("1831.SR", path)
    assert src.load_official("1180.SR", path) == {}


# ---------------------------------------------------------------- الاختيار

def test_missing_revenue_is_derived_from_same_source():
    # أرقام مهارة الفعلية للربع الثاني 2026
    out = decide({("3M", Q[3], "GrossProfit"): 99148444.0,
                  ("3M", Q[3], "CostOfRevenue"): 831005122.0})
    got = out[(Q[3], "TotalRevenue")]
    assert (got["value"], got["derived"]) == (930153566.0, True)


def test_second_source_fills_missing_quarter():
    out = decide(series("NetIncome", [1, 2, 3, 4]), series("NetIncome", [1, 2, 3, 4, 5]))
    assert out[(Q[4], "NetIncome")]["source"] == "stockanalysis"
    assert out[(Q[0], "NetIncome")]["status"] == "confirmed"


def test_conflict_goes_to_the_consistent_source():
    good = {**series("OperatingCashFlow", [100]), **series("CapitalExpenditure", [-20]),
            **series("FreeCashFlow", [80])}
    bad = {**good, ("3M", Q[0], "OperatingCashFlow"): 200}
    got = decide(bad, good)[(Q[0], "OperatingCashFlow")]
    assert (got["value"], got["status"]) == (100, "arbitrated")
    assert decide(good, bad)[(Q[0], "OperatingCashFlow")]["source"] == "yahoo"


def test_quarters_must_add_up_to_the_agreed_year():
    quarters = ["2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31"]
    good = {("3M", q, "NetIncome"): 10.0 for q in quarters}
    good[("12M", "2025-12-31", "NetIncome")] = 40.0
    bad = {**good, ("3M", "2025-06-30", "NetIncome"): 20.0}
    got = decide(bad, good)[("2025-06-30", "NetIncome")]
    assert (got["value"], got["source"]) == (10.0, "stockanalysis")


def test_undecidable_conflict_is_flagged_and_official_wins():
    # ربح مهارة للربع الثالث 2025: Yahoo لا يطابق إفصاح الشركة
    yahoo, second = series("NetIncome", [44.46e6]), series("NetIncome", [50e6])
    assert decide(yahoo, second)[(Q[0], "NetIncome")]["status"] == "unresolved"
    got = decide(yahoo, second, series("NetIncome", [61.4e6]))[(Q[0], "NetIncome")]
    assert (got["value"], got["source"]) == (61.4e6, "official")


def test_derived_value_is_not_evidence():
    yahoo = {**series("CostOfRevenue", [60]), **series("GrossProfit", [40])}
    second = series("TotalRevenue", [130])
    assert decide(yahoo, second)[(Q[0], "TotalRevenue")]["status"] == "unresolved"


def test_different_definitions_never_mix_in_one_series():
    out = decide(series("TotalRevenue", [100, 110, 120, 130]),
                 series("TotalRevenue", [90, 99, 108, 117, 126]))
    values = [out[(p, "TotalRevenue")]["value"] for p in Q]
    assert values == [90, 99, 108, 117, 126]


def test_expected_quarter_respects_filing_deadlines():
    assert rec.expected_quarter(date(2026, 12, 24)) == "2026-09-30"
    assert rec.expected_quarter(date(2026, 11, 1)) == "2026-06-30"
    assert rec.expected_quarter(date(2027, 2, 20)) == "2026-09-30"
    assert rec.expected_quarter(date(2027, 4, 5)) == "2026-12-31"


# ---------------------------------------------------------------- السلسلة

class TwoSources(FakeYahoo):
    """Yahoo ناقص + صفحات StockAnalysis من بيانات كاملة."""

    def __init__(self, yahoo, full):
        super().__init__(yahoo)
        self.full, self.second_down = full, False

    def get(self, url, **kwargs):
        if "stockanalysis" not in url:
            return super().get(url, **kwargs)
        if self.second_down or "quarterly" not in url:
            return HttpResponse({}, 503)
        names = {"TotalRevenue": "Revenue", "NetIncome": "Net Income"}
        periods = sorted(self.full["quarterlyTotalRevenue"])
        response = HttpResponse({})
        response.text = page(
            [[label] + [f"{self.full['quarterly' + item][p] / 1e6:.6f}" for p in periods]
             for item, label in names.items()],
            header=["Period Ending"] + [src_label(p) for p in periods],
            top=["Fiscal Quarter"] + ["Q"] * len(periods))
        return response


def src_label(period):
    y, m, d = map(int, period.split("-"))
    return f"{list(src.MONTHS)[m - 1].title()} {d}, {y}"


def test_pipeline_fills_yahoo_gaps_and_survives_second_source_outage(load):
    full, last = company(1e9), quarter_ends()[-1]
    yahoo = {k: {p: v for p, v in values.items() if p != last}
             for k, values in full.items() if k != "quarterlyTotalRevenue"}
    db = FakeSupabase([stock(1, "1831.SR")])
    web = TwoSources({"1831.SR": yahoo}, full)
    pipeline = load(db, web)("financial_data")

    def stored(metric, period):
        return next((r for r in db.tables["financial_statements"]
                     if (r["metric"], r["period_end"]) == (metric, period)), None)

    pipeline.run_financial_pipeline()
    row = stored("quarterlyTotalRevenue", last)
    assert row["source"] == "stockanalysis"
    assert row["value"] == pytest.approx(full["quarterlyTotalRevenue"][last])
    assert db.tables["statement_checks"]

    web.second_down = True
    pipeline.run_financial_pipeline()
    assert stored("quarterlyTotalRevenue", last) == row


def test_missing_checks_table_does_not_stop_the_import(load, capsys):
    db = FakeSupabase([stock(1, "1831.SR")])
    db.denied.add(("upsert", "statement_checks"))
    load(db, FakeYahoo({"1831.SR": company(1e9)}))("financial_data").run_financial_pipeline()
    assert db.tables["financial_statements"]
    assert "::warning::" in capsys.readouterr().out
