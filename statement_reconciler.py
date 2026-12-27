"""
اختيار الرقم الأدق لكل بند من عدة مصادر. منطق خالص بلا شبكة ولا قاعدة بيانات.

الأولوية: إفصاح رسمي > اتفاق المصدرين > المصدر المتسق حسابيًا > مصدر وحيد.
الخلاف الذي لا يُحسم لا يُخفى: يُحفظ بحالة "unresolved".
"""

from collections import defaultdict
from datetime import date
from statistics import median

TOLERANCE = 0.01            # فرق حتى 1% يعد اتفاقًا
FLOW_ITEMS = {
    "TotalRevenue", "CostOfRevenue", "GrossProfit", "OperatingIncome",
    "PretaxIncome", "TaxProvision", "NetIncome", "OperatingCashFlow",
    "InvestingCashFlow", "FinancingCashFlow", "CapitalExpenditure", "FreeCashFlow",
}

# حالات تحتاج مراجعة بشرية أو إفصاحًا رسميًا
REVIEW = ("unresolved", "series_conflict")

# item = مجموع (معامل × بند)
IDENTITIES = [
    {"TotalRevenue": 1, "CostOfRevenue": -1, "GrossProfit": -1},
    {"FreeCashFlow": 1, "OperatingCashFlow": -1, "CapitalExpenditure": -1},
    {"NetIncome": 1, "PretaxIncome": -1, "TaxProvision": 1},
]
# صافي الربح لا يُشتق: قد توجد حقوق أقلية
DERIVABLE = IDENTITIES[:2]

CORE_ITEMS = {
    "standard": ["TotalRevenue", "GrossProfit", "OperatingIncome", "NetIncome",
                 "TotalAssets", "StockholdersEquity", "OperatingCashFlow"],
    "bank": ["TotalRevenue", "NetIncome", "TotalAssets",
             "TotalLiabilitiesNetMinorityInterest", "StockholdersEquity"],
    "insurance": ["TotalRevenue", "NetIncome", "TotalAssets",
                  "TotalLiabilitiesNetMinorityInterest", "StockholdersEquity"],
}


def close(a, b, tolerance=TOLERANCE):
    # دقة العرض في المصدر الثاني: 0.01 مليون للمبالغ، و0.01 ريال لربحية السهم
    rounding = 1e4 if max(abs(a), abs(b)) > 1e4 else 0.0101
    return abs(a - b) <= tolerance * max(abs(a), abs(b)) + rounding


def derive_missing(values):
    """يكمل البند الناقص من نفس المصدر ونفس الفترة. يعيد (values, derived_keys)."""
    values, derived = dict(values), set()
    for period_type, period_end in {key[:2] for key in values}:
        for identity in DERIVABLE:
            missing = [i for i in identity if (period_type, period_end, i) not in values]
            if len(missing) != 1:
                continue
            item = missing[0]
            total = sum(
                factor * values[(period_type, period_end, other)]
                for other, factor in identity.items() if other != item)
            key = (period_type, period_end, item)
            values[key] = -total / identity[item]
            derived.add(key)
    return values, derived


def quarters_of_year(year_end):
    year, month, _ = map(int, year_end.split("-"))
    ends = []
    for _ in range(4):
        day = {2: 29 if year % 4 == 0 else 28, 4: 30, 6: 30, 9: 30, 11: 30}.get(month, 31)
        ends.append(f"{year}-{month:02d}-{day:02d}")
        month -= 3
        if month <= 0:
            year, month = year - 1, month + 12
    return ends


def consistency_votes(key, values, derived, annual_agreed):
    """كم اختبارًا حسابيًا مستقلًا ينجح فيه رقم هذا المصدر (نجاح, مجموع)."""
    period_type, period_end, item = key
    passed = total = 0

    for identity in IDENTITIES:
        keys = {i: (period_type, period_end, i) for i in identity}
        # البند المشتق يحقق المعادلة دائمًا، فلا يعد دليلًا
        if item not in identity or any(
                k not in values or k in derived for k in keys.values()):
            continue
        gap = sum(f * values[keys[i]] for i, f in identity.items())
        total += 1
        passed += abs(gap) <= TOLERANCE * max(abs(values[k]) for k in keys.values())

    if period_type == "3M" and item in FLOW_ITEMS:
        for year_end, annual in annual_agreed.get(item, {}).items():
            quarters = [("3M", q, item) for q in quarters_of_year(year_end)]
            if key in quarters and all(q in values for q in quarters):
                total += 1
                passed += close(sum(values[q] for q in quarters), annual)

    return passed, total


def reconcile(sources, derived=None):
    """
    sources: {"yahoo": values, "stockanalysis": values, "official": values}
    يعيد قائمة قرارات، قرار لكل (فترة، بند).
    """
    derived = derived or {}
    yahoo = sources.get("yahoo", {})
    second = sources.get("stockanalysis", {})
    official = sources.get("official", {})

    annual_agreed = defaultdict(dict)
    for key, value in {**{k: v for k, v in yahoo.items()
                          if k in second and close(v, second[k])}, **official}.items():
        if key[0] == "12M":
            annual_agreed[key[2]][key[1]] = value

    # سلسلة يختلف فيها المصدران في أغلب الفترات تؤخذ كلها من مصدر واحد،
    # لأن خلط المصدرين داخلها يصنع نموًا وهميًا:
    #   نسبة ثابتة     -> "definition"      تعريف مختلف للبند
    #   نسبة متقلبة    -> "series_conflict" خلاف حقيقي يحتاج مراجعة
    series = defaultdict(set)
    for period_type, period_end, item in set(yahoo) | set(second):
        series[(period_type, item)].add(period_end)

    primary = {}
    for (period_type, item), periods in series.items():
        pairs = [(yahoo[k], second[k]) for p in periods
                 if (k := (period_type, p, item)) in yahoo and k in second]
        different = [(a, b) for a, b in pairs if not close(a, b)]
        if len(pairs) < 3 or len(different) * 2 <= len(pairs):
            continue

        ratios = [a / b for a, b in different if b and a / b > 0]
        middle = median(ratios) if ratios else 0
        steady = [r for r in ratios if abs(r - middle) <= 0.05 * middle]
        status = ("definition" if len(steady) * 3 >= len(pairs) * 2
                  else "series_conflict")

        def rank(name):
            own = [p for p in periods if (period_type, p, item) in sources[name]]
            passed = failed = 0
            for period_end in own:
                good, total = consistency_votes(
                    (period_type, period_end, item), sources[name],
                    derived.get(name, set()), annual_agreed)
                passed, failed = passed + good, failed + total - good
            # الإفصاح الرسمي يحكم على السلسلة كلها: من يخالفه لا تُؤخذ منه بقية فتراتها.
            agreed = [close(sources[name][k], official[k]) for p in own
                      if (k := (period_type, p, item)) in official]
            return (sum(agreed) - agreed.count(False), -failed,
                    max(own), len(own), name == "yahoo")

        primary[(period_type, item)] = (max(("yahoo", "stockanalysis"), key=rank), status)

    decisions = []
    for key in sorted(set(yahoo) | set(second) | set(official)):
        period_type, period_end, item = key
        a, b = yahoo.get(key), second.get(key)
        chosen = primary.get((period_type, item))

        if key in official:
            value, source, status = official[key], "official", "official"
        elif chosen:
            source, status = chosen
            value = sources[source].get(key)
            if value is None:
                status = "gap"
        elif a is None or b is None:
            source = "yahoo" if b is None else "stockanalysis"
            value, status = (a if b is None else b), "single"
        elif close(a, b):
            value, source, status = a, "yahoo", "confirmed"
        else:
            value, source, status = arbitrate(
                key, yahoo, second, derived, annual_agreed)

        decisions.append({
            "period_type": period_type, "period_end": period_end, "item": item,
            "value": value, "source": source, "status": status,
            "yahoo_value": a, "stockanalysis_value": b,
            "official_value": official.get(key),
            "derived": key in derived.get(source, ()),
        })
    return align_free_cash_flow(decisions)


def align_free_cash_flow(decisions):
    """التدفق الحر = التشغيلي + الرأسمالي المعتمدان، حتى لو جاء كل منهما من مصدر."""
    index = {(d["period_type"], d["period_end"], d["item"]): d for d in decisions}
    for (period_type, period_end, item), decision in index.items():
        if item != "FreeCashFlow" or decision["source"] == "official":
            continue
        parts = [index.get((period_type, period_end, name))
                 for name in ("OperatingCashFlow", "CapitalExpenditure")]
        if any(part is None or part["value"] is None for part in parts):
            continue
        total = sum(part["value"] for part in parts)
        weakest = next((p for p in parts if p["status"] in REVIEW), parts[1])
        if decision["value"] is None or not close(decision["value"], total):
            decision.update(value=total, source=parts[1]["source"], derived=True,
                            status=weakest["status"])
        elif decision["status"] in REVIEW:
            decision["status"] = weakest["status"]
    return decisions


def arbitrate(key, yahoo, second, derived, annual_agreed):
    # كلا المصدرين متسق داخل الفترة نفسها = رقم أصلي ورقم أعادت الشركة عرضه.
    # مجموع السنة ينحاز للأصلي، فلا يصلح حكمًا هنا؛ يحسمه الإفصاح الرسمي.
    if all(
        (votes := consistency_votes(key, values, derived.get(name, set()), {}))[1]
        and votes[0] == votes[1]
        for name, values in (("yahoo", yahoo), ("stockanalysis", second))
    ):
        return yahoo[key], "yahoo", "unresolved"

    scores = {}
    for name, values in (("yahoo", yahoo), ("stockanalysis", second)):
        passed, total = consistency_votes(
            key, values, derived.get(name, set()), annual_agreed)
        # إنفاق رأسمالي موجب = خطأ طرح تراكمي في المصدر
        if key[2] == "CapitalExpenditure":
            total += 1
            passed += values[key] <= 0
        scores[name] = (passed, total)

    # الحسم يتطلب دليلًا مع أحدهما ودليلًا ضد الآخر
    for name, other, values in (("yahoo", "stockanalysis", yahoo),
                                ("stockanalysis", "yahoo", second)):
        if (scores[name][0] == scores[name][1] > 0
                and scores[other][0] < scores[other][1]):
            return values[key], name, "arbitrated"

    return yahoo[key], "yahoo", "unresolved"


def expected_quarter(today):
    """آخر ربع انتهت مهلة إعلانه تقريبًا: 45 يومًا للربع و90 يومًا للسنوي."""
    year, month = today.year, today.month
    while True:
        month -= 1
        if month == 0:
            year, month = year - 1, 12
        if month % 3 == 0:
            end = date(year, month, 31 if month in (3, 12) else 30)
            if (today - end).days >= (90 if month == 12 else 45):
                return end.isoformat()


def completeness(decisions, model, today):
    """ما ينقص آخر ربع متاح، وهل الشركة متأخرة عن المتوقع."""
    available = {(d["period_end"], d["item"]) for d in decisions
                 if d["period_type"] == "3M" and d["value"] is not None}
    core = CORE_ITEMS.get(model, CORE_ITEMS["standard"])
    periods = sorted({p for p, item in available if item in core})
    latest = periods[-1] if periods else None
    expected = expected_quarter(today)
    return {
        "latest": latest,
        "expected": expected,
        "late": latest is None or latest < expected,
        "missing": [i for i in core if (latest, i) not in available],
        "unresolved": [f"{d['item']}@{d['period_end']}" for d in decisions
                       if d["status"] in REVIEW and d["item"] in core],
    }
