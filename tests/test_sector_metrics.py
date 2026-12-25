import pytest

from sector_metrics import bank_sector_metrics, insurance_sector_metrics
from statement_sources import parse_statement


def q(**values):
    return {f"quarterly{name}": value for name, value in values.items()}


def test_bank_ratios_by_hand():
    now = q(NetInterestIncome=20, RevenueBeforeProvisions=30, TotalRevenue=28,
            NonInterestExpense=9, TotalAssets=2000, GrossLoans=1000,
            LoanLossAllowance=-15, TotalDeposits=1250)
    result = bank_sector_metrics(now, q(GrossLoans=800, TotalDeposits=1000))
    assert result == pytest.approx({
        "bank_q_net_interest_margin": 4, "bank_q_cost_to_income": 30,
        "bank_q_cost_of_risk": .8, "bank_q_allowance_to_loans": 1.5,
        "bank_q_loans_to_deposits": 80, "bank_q_loans_growth_yoy": 25,
        "bank_q_deposits_growth_yoy": 25})


def test_insurance_ratios_by_hand():
    now = q(PremiumRevenue=100, PolicyBenefits=80, PolicyAcquisitionCosts=5,
            SellingGeneralAdministrative=8, InsuranceLiabilities=300, StockholdersEquity=100)
    result = insurance_sector_metrics(now, q(PremiumRevenue=80))
    assert result == pytest.approx({
        "insurance_q_loss_ratio": 80, "insurance_q_expense_ratio": 13,
        "insurance_q_combined_ratio": 93, "insurance_q_reserves_to_equity": 300,
        "insurance_q_premium_growth_yoy": 25})


def test_missing_items_stay_missing():
    assert set(bank_sector_metrics({}, None).values()) == {None}
    assert insurance_sector_metrics(q(PremiumRevenue=100, PolicyBenefits=80), None)[
        "insurance_q_combined_ratio"] is None


def test_new_items_are_read_from_the_page():
    html = """<p>Millions SAR</p><table>
    <tr><td>Period Ending</td><td>Sep 30, 2026</td></tr>
    <tr><td>Gross Loans</td><td>257,215</td></tr>
    <tr><td>Allowance for Loan Losses</td><td>-4,504</td></tr>
    <tr><td>Total Deposits</td><td>258,568</td></tr></table>"""
    values = parse_statement(html, "3M", "balance_sheet")
    assert values[("3M", "2026-09-30", "GrossLoans")] == 257215e6
    assert values[("3M", "2026-09-30", "LoanLossAllowance")] == -4504e6
