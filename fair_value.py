"""
نطاق القيمة التقديرية: طريقتان مستقلتان لكل نوع شركة، ثلاثة سيناريوهات، وحساسية.

حساب بحت بلا قاعدة ولا شبكة. نطاق تقديري وليس سعرًا مستهدفًا ولا توصية.
"""

from collections import namedtuple
from statistics import mean, median, quantiles

from common import consecutive_tail

# افتراضات مكتوبة. تقديرية، وتُغير هنا فقط.
REQUIRED_RETURN = {"low": 0.11, "base": 0.10, "high": 0.09}   # عائد خالٍ من المخاطر ~5% + علاوة ~5%
TERMINAL_GROWTH = {"low": 0.015, "base": 0.025, "high": 0.03}
GROWTH_SHIFT = {"low": -0.03, "base": 0.0, "high": 0.03}
MAX_GROWTH = 0.08            # لا يُفترض نمو أسرع من هذا خمس سنوات
YEARS = 5
MIN_HISTORY = 24             # شهرًا من المكررات
ABNORMAL_INCOME = 2.0        # ربح السنة مقابل وسيط السنوات: استثنائي فوق هذا
MAX_METHOD_GAP = 1.0         # الطريقتان أبعد من ضعف بعضهما: لا يُعرض نطاق
SCENARIOS = ("low", "base", "high")

# يُحفظ الرقم في valuation_fair_status. 0 = نطاق صالح. لا تُغيّر الأرقام القديمة
REASONS = {
    1: "أرباع ناقصة", 2: "خسارة", 3: "حقوق سالبة أو ناقصة", 4: "ربح استثنائي",
    5: "أقل من 3 سنوات أرباح", 6: "عائد حقوق ضعيف", 7: "تدفق حر سالب أو تاريخ قصير",
    8: "تاريخ المكررات قصير", 9: "الطريقتان متباعدتان",
}

FairValue = namedtuple("FairValue", "values status")


def trailing_sums(series, count=4):
    """{نهاية الربع: مجموع آخر 4 أرباع متصلة}"""

    periods, sums = sorted(series), {}
    for index in range(count, len(periods) + 1):
        window = periods[index - count:index]
        if len(consecutive_tail(window)) == count:
            sums[window[-1]] = sum(series[p] for p in window)
    return sums


def yearly(sums, latest, count):
    """قيم سنوية غير متداخلة: آخر سنة، والتي قبلها، ..."""

    found = []
    for back in range(count):
        key = next((p for p in sums if p[:7] == f"{int(latest[:4]) - back}{latest[4:7]}"), None)
        if key is None:
            break
        found.append(sums[key])
    return found


def discounted_cash(flow, growth, rate, terminal):
    value, current = 0.0, flow
    for year in range(1, YEARS + 1):
        current *= 1 + growth
        value += current / (1 + rate) ** year
    return value + current * (1 + terminal) / (rate - terminal) / (1 + rate) ** YEARS


def justified_book(equity, roe, growth, rate):
    """قيمة الحقوق = الدفترية × (العائد - النمو) ÷ (العائد المطلوب - النمو)"""

    return equity * (roe - growth) / (rate - growth)


def revenue_growth(data, latest):
    totals = yearly(trailing_sums(data.get("quarterlyTotalRevenue", {})), latest, 4)
    if len(totals) < 3 or totals[-1] <= 0 or totals[0] <= 0:
        return None
    return (totals[0] / totals[-1]) ** (1 / (len(totals) - 1)) - 1


def clamp_growth(growth):
    return max(-0.05, min(MAX_GROWTH, growth))


def from_multiples(history, amount):
    """ربع ووسيط وثلاثة أرباع مكررات الشركة نفسها."""

    low, base, high = quantiles(history, n=4)
    return {"low": low * amount, "base": base * amount, "high": high * amount}


def estimate(data, model, shares, latest, pe_history, pb_history):
    """
    data: {"quarterlyNetIncome": {تاريخ: قيمة}} حتى تاريخ التقييم فقط.
    يعيد FairValue(values أو None، رقم السبب من REASONS).
    """
    income = yearly(trailing_sums(data.get("quarterlyNetIncome", {})), latest, 5)
    equity = data.get("quarterlyStockholdersEquity", {}).get(latest)
    if not income:
        return FairValue(None, 1)
    if income[0] <= 0:
        return FairValue(None, 2)
    if not equity or equity <= 0:
        return FairValue(None, 3)
    if len(income) < 3:
        return FairValue(None, 5)
    usual = median(income[1:])
    if usual <= 0 or not 1 / ABNORMAL_INCOME <= income[0] / usual <= ABNORMAL_INCOME:
        return FairValue(None, 4)

    status = 8
    methods = {}
    if model in ("bank", "insurance"):
        roe = mean(income[:3]) / equity

        def intrinsic(scenario, rate=0.0, growth=0.0):
            return justified_book(
                equity, roe, TERMINAL_GROWTH[scenario] + growth,
                REQUIRED_RETURN[scenario] + rate)

        if len(pb_history) >= MIN_HISTORY:
            methods["history"] = from_multiples(pb_history, equity)
        if roe > TERMINAL_GROWTH["high"] + 0.01:
            methods["intrinsic"] = {s: intrinsic(s) for s in SCENARIOS}
        else:
            status = 6
    else:
        flows = yearly(trailing_sums(data.get("quarterlyFreeCashFlow", {})), latest, 3)
        pace = revenue_growth(data, latest)

        def intrinsic(scenario, rate=0.0, growth=0.0):
            return discounted_cash(
                mean(flows), clamp_growth(pace + GROWTH_SHIFT[scenario]) + growth,
                REQUIRED_RETURN[scenario] + rate, TERMINAL_GROWTH[scenario])

        if len(pe_history) >= MIN_HISTORY:
            methods["history"] = from_multiples(pe_history, income[0])
        if len(flows) == 3 and mean(flows) > 0 and pace is not None:
            methods["intrinsic"] = {s: intrinsic(s) for s in SCENARIOS}
        else:
            status = 7

    if len(methods) < 2:
        return FairValue(None, status)

    first, second = methods["history"]["base"], methods["intrinsic"]["base"]
    gap = max(first, second) / min(first, second) - 1
    if gap > MAX_METHOD_GAP:
        return FairValue(None, 9)

    base = methods["intrinsic"]["base"]
    return FairValue({
        **{f"valuation_fair_{s}": mean(m[s] for m in methods.values()) / shares
           for s in SCENARIOS},
        "valuation_method_gap": gap * 100,
        "valuation_sensitivity_rate": (intrinsic("base", rate=0.01) / base - 1) * 100,
        "valuation_sensitivity_growth": (intrinsic("base", growth=-0.01) / base - 1) * 100,
    }, 0)
