"""
مؤشرات خاصة بالبنوك والتأمين من بنود المصدر الثاني. حساب بحت.

من مصدر واحد، ولا تدخل في الدرجة حتى يثبت أثرها. القروض المتعثرة وكفاية رأس المال
ليست في المصدرين: تُدخل من القوائم الرسمية في official_ratios.csv عند الفحص الربعي.
غير متاح: نسبة المصاريف وهامش الملاءة (تأمين).
"""

import csv
from pathlib import Path

OFFICIAL_RATIOS = Path(__file__).with_name("official_ratios.csv")
OFFICIAL_TITLES = {
    "npl_ratio": "التمويل المتعثر إلى إجمالي التمويل (رسمي)",
    "capital_adequacy": "كفاية رأس المال (رسمي)",
}


def ratio_rows(path=OFFICIAL_RATIOS):
    if not Path(path).exists():
        return []
    with open(path, encoding="utf-8-sig", newline="") as handle:
        return [r for r in csv.DictReader(handle) if r["url"].startswith("https://")]


def official_ratios(symbol, period_end, path=OFFICIAL_RATIOS):
    """{عنوان: نسبة مئوية} للفترة نفسها فقط: ربع لم يُدخل يبقى ناقصًا ولا يأخذ قيمة سابقه."""
    return {OFFICIAL_TITLES[row["name"]]: float(row["value"]) for row in ratio_rows(path)
            if row["symbol"] == symbol and row["period_end"] == str(period_end)}


def ratio(top, bottom, scale=100):
    if top is None or not bottom or bottom <= 0:
        return None
    return top / bottom * scale


def growth(now, before):
    return None if now is None else ratio(now - before, before) if before else None


def getter(period):
    def get(name):
        value = (period or {}).get(f"quarterly{name}")
        return None if value is None else float(value)
    return get


def bank_sector_metrics(current, year_ago):
    now, before = getter(current), getter(year_ago)
    gross, revenue = now("RevenueBeforeProvisions"), now("TotalRevenue")
    # المخصص بالفرق: إشارته في الصفحة قد تختلف بين البنوك
    provision = None if gross is None or revenue is None else gross - revenue
    income, allowance = now("NetInterestIncome"), now("LoanLossAllowance")
    return {
        # الأرباع محولة إلى معدل سنوي تقريبي ×4، وعلى أصول نهاية الربع
        "bank_q_net_interest_margin": ratio(income, now("TotalAssets"), 400),
        "bank_q_cost_to_income": ratio(now("NonInterestExpense"), gross),
        "bank_q_cost_of_risk": ratio(provision, now("GrossLoans"), 400),
        "bank_q_allowance_to_loans": ratio(
            None if allowance is None else abs(allowance), now("GrossLoans")),
        "bank_q_loans_to_deposits": ratio(now("GrossLoans"), now("TotalDeposits")),
        "bank_q_loans_growth_yoy": growth(now("GrossLoans"), before("GrossLoans")),
        "bank_q_deposits_growth_yoy": growth(now("TotalDeposits"), before("TotalDeposits")),
    }


def insurance_sector_metrics(current, year_ago):
    now, before = getter(current), getter(year_ago)
    premiums, claims = now("PremiumRevenue"), now("PolicyBenefits")
    return {
        # إجمالية قبل حصة معيدي التأمين. لا نسبة مصاريف ولا نسبة مجمعة: المصدر
        # يسجل مصاريف السنة كلها في الربع الرابع، فتظهر نسبة مجمعة 136% وهمية
        "insurance_q_loss_ratio": ratio(claims, premiums),
        "insurance_q_reserves_to_equity": ratio(
            now("InsuranceLiabilities"), now("StockholdersEquity")),
        "insurance_q_premium_growth_yoy": growth(premiums, before("PremiumRevenue")),
    }
