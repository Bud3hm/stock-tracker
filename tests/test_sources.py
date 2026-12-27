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
    return {(period_type, p, item): v * 1e6 for p, v in zip(Q, values)}


def decide(yahoo, second=None, official=None):
    y, dy = rec.derive_missing(yahoo)
    s, ds = rec.derive_missing(second or {})
    out = rec.reconcile({"yahoo": y, "stockanalysis": s, "official": official or {}},
                        {"yahoo": dy, "stockanalysis": ds})
    return {(d["period_end"], d["item"]): d for d in out if d["period_type"] == "3M"}


# ---------------------------------------------------------------- القراءة

def test_page_units_definitions_and_labels():
    income = src.parse_statement(page([
        ["Revenue", "949.87", "930.15"], ["Revenue Growth (YoY)", "20.28%", "23.14%"],
        ["Net Income", "45.39", "(5.5)"], ["Net Income to Common", "1", "2"],
        ["EPS (Diluted)", "0.08", "-"]]), "3M", "income_statement")
    balance = src.parse_statement(page([
        ["Shareholders' Equity", "1,000", "900"], ["Minority Interest", "40", "-"],
    ]), "3M", "balance_sheet")
    cash = src.parse_statement(page([
        ["Net Income", "67.5", "1"], ["Capital Expenditures", "-79.3", "-5"],
        ["Sale (Purchase) of Intangibles", "-74.4", "-"]]), "3M", "cash_flow")
    now, before = "2026-09-30", "2026-06-30"
    assert income[("3M", now, "TotalRevenue")] == pytest.approx(949.87e6)
    assert income[("3M", now, "NetIncome")] == pytest.approx(45.39e6)
    assert income[("3M", before, "NetIncome")] == pytest.approx(-5.5e6)
    assert income[("3M", now, "DilutedEPS")] == 0.08
    assert balance[("3M", now, "StockholdersEquity")] == pytest.approx(960e6)
    assert balance[("3M", before, "StockholdersEquity")] == pytest.approx(900e6)
    assert cash == {("3M", now, "CapitalExpenditure"): pytest.approx(-153.7e6),
                    ("3M", before, "CapitalExpenditure"): pytest.approx(-5e6)}


def test_ttm_column_is_not_a_fiscal_year():
    values = src.parse_statement(page(
        [["Revenue", "4000", "3112"]], top=("Fiscal Year", "TTM", "FY 2025"),
        header=("Period Ending", "Sep '26 Sep 30, 2026", "Dec '25 Dec 31, 2025")), "12M", "income_statement")
    assert values == {("12M", "2025-12-31", "TotalRevenue"): 3112e6}


@pytest.mark.parametrize("text", ["Sep 30, 2026", "Sep '26", "Sep 2026",
                                  "Sep 30, 2026 Sep '26"])
def test_period_formats(text):
    assert src.parse_period(text) == "2026-09-30"


def test_unknown_unit_is_rejected():
    with pytest.raises(ValueError):
        src.parse_statement(page([["Revenue", "1", "2"]], unit="Financials"), "3M", "income_statement")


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
    bad = {**good, ("3M", Q[0], "OperatingCashFlow"): 200e6}
    got = decide(bad, good)[(Q[0], "OperatingCashFlow")]
    assert (got["value"], got["status"]) == (100e6, "arbitrated")
    assert decide(good, bad)[(Q[0], "OperatingCashFlow")]["source"] == "yahoo"


def test_quarters_must_add_up_to_the_agreed_year():
    quarters = ["2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31"]
    good = {("3M", q, "NetIncome"): 10e6 for q in quarters}
    good[("12M", "2025-12-31", "NetIncome")] = 40e6
    bad = {**good, ("3M", "2025-06-30", "NetIncome"): 20e6}
    got = decide(bad, good)[("2025-06-30", "NetIncome")]
    assert (got["value"], got["source"]) == (10e6, "stockanalysis")


def test_every_official_row_is_usable_and_unique():
    import csv
    with open(src.OFFICIAL_FILE, encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    keys = {(r["symbol"], r["period_type"], r["period_end"], r["item"]) for r in rows}
    assert len(keys) == len(rows)
    loaded = {s: src.load_official(s) for s in {r["symbol"] for r in rows}}
    assert sum(map(len, loaded.values())) == len(rows)
    # الربح الإجمالي = الإيراد - التكلفة في كل ربع أُدخلت بنوده الثلاثة
    for values in loaded.values():
        for (kind, end, item), gross in values.items():
            if item == "GrossProfit":
                parts = [values[(kind, end, i)] for i in ("TotalRevenue", "CostOfRevenue")]
                assert parts[0] - parts[1] == gross


def test_undecidable_conflict_is_flagged_and_official_wins():
    # ربح مهارة للربع الثالث 2025: Yahoo لا يطابق إفصاح الشركة
    yahoo, second = series("NetIncome", [44.46]), series("NetIncome", [50])
    assert decide(yahoo, second)[(Q[0], "NetIncome")]["status"] == "unresolved"
    got = decide(yahoo, second, series("NetIncome", [61.4]))[(Q[0], "NetIncome")]
    assert (got["value"], got["source"]) == (61.4e6, "official")


def test_official_disclosure_decides_the_whole_conflicting_series():
    # نقد الإنماء: Yahoo يطابق الإفصاح، والمصدر الآخر أطول لكنه يخالفه
    item = "OperatingCashFlow"
    yahoo = {k: v for k, v in series(item, [0, 578, -217, -2850, 8057]).items() if k[1] != Q[0]}
    second = series(item, [-7481, 4551, -12447, -8500, 1395])
    before = decide(yahoo, second)
    assert before[(Q[3], item)]["value"] == -8500e6
    got = decide(yahoo, second, {("3M", Q[4], item): 8057e6})
    assert (got[(Q[3], item)]["value"], got[(Q[3], item)]["source"]) == (-2850e6, "yahoo")
    assert got[(Q[0], item)]["value"] is None and got[(Q[0], item)]["status"] == "gap"
    # والعكس: إفصاح يوافق المصدر الآخر يبقيه
    assert decide(yahoo, second, {("3M", Q[4], item): 1395e6})[(Q[3], item)]["value"] == -8500e6


def test_restated_quarter_is_not_decided_by_the_old_annual_total():
    # مهارة 2025: الربع الثالث أُعيد عرضه من 44.46 إلى 61.4 بعد إعلان السنة
    ends = ["2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31"]
    old = {("3M", q, "NetIncome"): v * 1e6 for q, v in zip(ends, [44.46, 44.38, 44.46, 139.46])}
    old[("12M", "2025-12-31", "NetIncome")] = 272.77e6
    for item, value in (("PretaxIncome", 48.13e6), ("TaxProvision", 3.67e6)):
        old[("3M", ends[2], item)] = value
    new = {**old, ("3M", ends[2], "NetIncome"): 61.4e6, ("3M", ends[2], "PretaxIncome"): 65.07e6}
    assert decide(old, new)[(ends[2], "NetIncome")]["status"] == "unresolved"


def test_derived_value_is_not_evidence():
    yahoo = {**series("CostOfRevenue", [60]), **series("GrossProfit", [40])}
    second = series("TotalRevenue", [130])
    assert decide(yahoo, second)[(Q[0], "TotalRevenue")]["status"] == "unresolved"


def test_different_definitions_never_mix_in_one_series():
    out = decide(series("TotalRevenue", [100, 110, 120, 130]),
                 series("TotalRevenue", [90, 99, 108, 117, 126]))
    values = [out[(p, "TotalRevenue")]["value"] for p in Q]
    assert values == [v * 1e6 for v in (90, 99, 108, 117, 126)]


def test_erratic_series_uses_one_source_and_is_flagged():
    out = decide(series("NetIncome", [10, 20, 30, 40]),
                 series("NetIncome", [12, 15, 45, 41, 50]))
    got = [out[(p, "NetIncome")] for p in Q]
    assert {d["source"] for d in got} == {"stockanalysis"}
    assert {d["status"] for d in got} == {"series_conflict"}


def test_positive_capex_is_rejected_and_fcf_follows_the_choice():
    # STC الربع الرابع 2025: المصدر الثاني أعطى إنفاقًا رأسماليًا موجبًا
    ocf = series("OperatingCashFlow", [6990.4])
    out = decide({**ocf, **series("CapitalExpenditure", [-5796.9])},
                 {**ocf, **series("CapitalExpenditure", [4509])})
    assert out[(Q[0], "CapitalExpenditure")]["value"] == -5796.9e6
    assert out[(Q[0], "FreeCashFlow")]["value"] == pytest.approx(1193.5e6)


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
        if self.second_down or "p=quarterly" not in url or "income" not in url:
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


def test_replaced_value_is_backed_up_and_choice_is_stable(load):
    full = company(1e9)
    periods = quarter_ends()
    yahoo = {k: dict(v) for k, v in full.items()}
    yahoo["quarterlyNetIncome"] = {
        p: v * (1.2 if i % 2 else 1.4)
        for i, (p, v) in enumerate(full["quarterlyNetIncome"].items())}
    for metric in yahoo:                       # المصدر الثاني يغطي ربعًا أحدث
        yahoo[metric].pop(periods[-1], None)
    db = FakeSupabase([stock(1, "4190.SR")])
    web = TwoSources({"4190.SR": yahoo}, full)
    pipeline = load(db, web)("financial_data")

    def income():
        return {r["period_end"]: (r["value"], r["source"])
                for r in db.tables["financial_statements"]
                if r["metric"] == "quarterlyNetIncome"}

    pipeline.run_financial_pipeline()
    first = income()
    assert {source for _, source in first.values()} == {"stockanalysis"}

    web.companies["4190.SR"] = {                # Yahoo توقف عن إرسال البند
        k: v for k, v in yahoo.items() if k != "quarterlyNetIncome"}
    pipeline.run_financial_pipeline()
    assert income() == first
    backup = {r["period_end"]: r["yahoo_value"] for r in db.tables["statement_checks"]
              if r["item"] == "NetIncome"}
    assert backup[periods[0]] == yahoo["quarterlyNetIncome"][periods[0]]


def test_without_backup_table_stored_values_are_not_replaced(load):
    full, periods = company(1e9), quarter_ends()
    db = FakeSupabase([stock(1, "4190.SR")])
    db.tables["financial_statements"] = [
        {"stock_id": 1, "metric": "quarterlyNetIncome", "period_end": p,
         "period_type": "3M", "value": 1e6 * (i + 1), "source": "yahoo"}
        for i, p in enumerate(periods[:-1])]
    db.denied |= {("select", "statement_checks"), ("upsert", "statement_checks")}
    load(db, TwoSources({"4190.SR": {}}, full))("financial_data").run_financial_pipeline()
    got = {r["period_end"]: r["value"] for r in db.tables["financial_statements"]
           if r["metric"] == "quarterlyNetIncome"}
    assert [got[p] for p in periods[:-1]] == [1e6 * (i + 1) for i in range(len(periods) - 1)]
    assert got[periods[-1]] == pytest.approx(full["quarterlyNetIncome"][periods[-1]])


def test_missing_checks_table_does_not_stop_the_import(load, capsys):
    db = FakeSupabase([stock(1, "1831.SR")])
    db.denied |= {("select", "statement_checks"), ("upsert", "statement_checks")}
    load(db, FakeYahoo({"1831.SR": company(1e9)}))("financial_data").run_financial_pipeline()
    assert db.tables["financial_statements"]
    assert "::warning::" in capsys.readouterr().out
