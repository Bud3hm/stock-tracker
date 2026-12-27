"""
الأرباع القديمة لكل شركة، وحالة كل رقم، ومقارنة مجموع أرباع السنة بالسنوي في Yahoo.

للعرض والتدقيق فقط: لا يغير رقمًا مخزنًا ولا درجة.
"""

from common import fetch_all
from confidence import is_verified, quarter_labels, with_third
from statement_reconciler import REVIEW, close

QUARTERS = 20
ITEMS = {
    "TotalRevenue": "revenue", "NetIncome": "net_income", "OperatingCashFlow": "operating_cash",
    "OperatingIncome": "operating_income", "TotalAssets": "assets",
    "StockholdersEquity": "equity", "TotalDebt": "debt"}
# تُجمع عبر السنة. بنود الميزانية أرصدة ولا تُجمع
YEARLY = {"TotalRevenue": "الإيرادات", "NetIncome": "صافي الربح",
          "OperatingCashFlow": "التدفق النقدي التشغيلي"}


def mark(row, stored):
    """c مصدران متفقان، s مصدر واحد، d مختلف عليه، None غير مفحوص."""

    if row is None or row["value"] is None or not close(float(row["value"]), stored):
        return None
    if is_verified(row):
        return "c"
    a, b = row.get("yahoo_value"), row.get("stockanalysis_value")
    differ = a is not None and b is not None and not close(float(a), float(b))
    return "d" if differ or row["status"] in REVIEW + ("official",) else "s"


def annual_checks(quarters, checks):
    """
    [{year, item, quarters, annual, gap, ok}] لكل سنة أرباعها الأربعة موجودة ولها سنوي في Yahoo.
    quarters: {بند: {2026-09: قيمة}}. التطابق لا يثبت أن كل ربع وحده صحيح.
    """

    found = []
    for row in checks:
        if (row["period_type"] != "12M" or row["item"] not in YEARLY
                or row.get("yahoo_value") is None):
            continue
        end, annual = str(row["period_end"])[:7], float(row["yahoo_value"])
        values = quarters.get(row["item"], {})
        labels = quarter_labels(end, 4)
        if any(label not in values for label in labels):
            continue
        total = sum(values[label] for label in labels)
        found.append({
            "year": end, "item": YEARLY[row["item"]], "quarters": total, "annual": annual,
            "gap": round(100 * (total - annual) / abs(annual), 1) if annual else None,
            "ok": close(total, annual)})
    return sorted(found, key=lambda f: (f["year"], f["item"]), reverse=True)


def build_history(statements, checks):
    """checks = None إن تعذرت قراءة سجل المقارنة: تظهر الأرقام بلا علامة ولا فحص سنوي."""

    # ربع قرر السجل أنه فجوة: المخزن بقية من مصدر استُبعد، فيظهر ناقصًا لا رقمًا
    gaps = {(r["item"], str(r["period_end"])[:7]) for r in checks or []
            if r["period_type"] == "3M" and r["value"] is None}
    quarters = {}
    for row in statements:
        item = row["metric"].removeprefix("quarterly")
        if row["value"] is not None and (item, str(row["period_end"])[:7]) not in gaps:
            quarters.setdefault(item, {})[str(row["period_end"])[:7]] = float(row["value"])
    known = {(r["item"], str(r["period_end"])[:7]): r
             for r in checks or [] if r["period_type"] == "3M"}
    labels = sorted({label for item in quarters.values() for label in item})
    # الربع المفقود في الوسط يظهر فارغًا، ولا يُقفز فوقه
    periods = quarter_labels(labels[-1], QUARTERS)[::-1] if labels else []
    periods = [p for p in periods if p >= labels[0]]
    return {
        "periods": periods,
        "items": {
            key: {"values": [quarters[item].get(p) for p in periods],
                  "marks": [mark(known.get((item, p)), quarters[item][p])
                            if p in quarters[item] else None for p in periods]}
            for item, key in ITEMS.items() if item in quarters},
        "annual": None if checks is None else annual_checks(quarters, checks)}


def read_history(supabase, stock_id, symbol):
    statements = fetch_all(
        lambda: supabase.table("financial_statements").select("metric,period_end,value")
        .eq("stock_id", stock_id).in_("metric", [f"quarterly{i}" for i in ITEMS]),
        ("period_end", "metric"))
    try:
        checks = with_third(fetch_all(
            lambda: supabase.table("statement_checks")
            .select("item,period_end,period_type,value,status,yahoo_value,stockanalysis_value")
            .eq("stock_id", stock_id).in_("item", list(ITEMS)),
            ("period_end", "period_type", "item")), symbol)
    except Exception as error:
        print(f"::warning::quarter_history: تعذرت قراءة statement_checks: {error}", flush=True)
        checks = None
    return build_history(statements, checks)
