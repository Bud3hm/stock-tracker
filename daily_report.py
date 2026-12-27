"""
تقرير يومي مقروء: الترتيب والتقييم السعري والأخبار في صفحة التشغيل على GitHub.

قراءة فقط. يُكتب في GITHUB_STEP_SUMMARY، وإلا يُطبع.
"""

import os
from datetime import datetime, timedelta, timezone

from supabase import create_client

from common import fetch_all
from confidence import (
    QUARTERS, data_confidence, load_evidence, missing_needs, model_coverage, with_third)
from fair_value import REASONS
import advisor
import outlook
import profit_model
from forward_test import HORIZON_DAYS, forward_results
from quarter_history import read_history
from sector_metrics import official_ratios

supabase = create_client(
    os.environ["SUPABASE_URL"],
    os.environ.get("SUPABASE_SECRET_KEY") or os.environ["SUPABASE_KEY"],
)

NEWS_DAYS = 14
EXPENSIVE_PE = 40
EXPENSIVE_PERCENTILE = 80
STRONG_SCORE = 70

METRICS = [
    "decision_score", "score_opportunity_score", "score_risk_score",
    "data_quality_score", "valuation_price", "valuation_price_date", "valuation_pe", "valuation_pb",
    "valuation_pe_percentile", "valuation_earnings_yield", "valuation_fair_status",
    "valuation_fair_low", "valuation_fair_base", "valuation_fair_high",
    "valuation_sensitivity_rate", "valuation_sensitivity_growth",
]

SECTOR_METRICS = {
    "bank_q_net_interest_margin": "هامش التمويل", "bank_q_cost_to_income": "التكلفة إلى الدخل",
    "bank_q_cost_of_risk": "تكلفة المخاطر", "bank_q_allowance_to_loans": "المخصصات إلى القروض",
    "bank_q_loans_to_deposits": "القروض إلى الودائع",
    "bank_q_loans_growth_yoy": "نمو القروض", "bank_q_deposits_growth_yoy": "نمو الودائع",
    "insurance_q_loss_ratio": "المطالبات إلى الإيراد (قبل إعادة التأمين)",
    "insurance_q_reserves_to_equity": "احتياطيات التأمين إلى الحقوق",
    "insurance_q_premium_growth_yoy": "نمو إيراد التأمين",
}
METRICS += SECTOR_METRICS
METRICS += outlook.NAMES
METRICS += advisor.NAMES
ENTRY_WORDS = {"good": "ادخل تدريجيًا", "neutral": "انتظر",
               "weak": "لا تدخل الآن", "bad": "ابتعد"}
QUARTER_WORDS = {1: "جيد", 0: "متساوٍ", -1: "سيئ"}

EVENT_NAMES = {
    "acquisition_merger": "استحواذ", "capital_action": "رأس المال",
    "credit_rating": "تصنيف ائتماني", "contract_award": "عقد",
    "dividend": "توزيعات", "financing_debt": "تمويل",
    "financial_results": "نتائج مالية", "legal_regulatory": "نظامي",
    "operational_event": "تشغيلي", "expansion": "توسع",
    "management_change": "إدارة",
}


def latest_metrics(stock_id):
    """كل المؤشرات من فترة آخر قرار، حتى لا يختلط ربعان."""

    rows = fetch_all(
        lambda: supabase.table("financial_metrics")
        .select("metric_name,metric_value,period_end")
        .eq("stock_id", stock_id)
        .in_("metric_name", METRICS),
        ("period_end", "metric_name"),
    )
    periods = [r["period_end"] for r in rows if r["metric_name"] == "decision_score"]
    if not periods:
        return None, {}
    period = max(periods)
    return period, {
        r["metric_name"]: float(r["metric_value"])
        for r in rows
        if r["period_end"] == period and r["metric_value"] is not None
    }


def data_trust(stock):
    """نسبة الأرقام المؤكدة، أو None إن غاب سجل المقارنة."""

    rows = fetch_all(
        lambda: supabase.table("statement_checks")
        .select("item,period_end,period_type,value,status,yahoo_value,stockanalysis_value")
        .eq("stock_id", stock["id"]).eq("period_type", "3M"),
        ("period_end", "item"))
    return data_confidence(with_third(rows, stock["symbol"]), stock.get("analysis_model") or "standard")


def percent_range(result):
    text = number(result["accuracy"], 0, "%")
    if result.get("low") is None:
        return text
    return f"{text} (المجال {number(result['low'])} إلى {number(result['high'])}%)"


def signal_text(evidence):
    """هل ثبت أن ترتيب الدرجة أفضل من الصدفة؟"""

    result = ((evidence or {}).get("horizons") or {}).get("3")
    if not result:
        return "غير مقاس", "لا يوجد قياس محفوظ"
    proven = result["low"] > 50
    return percent_range(result), (
        ("أفضل من الصدفة في قياس تجريبي" if proven else "لم يثبت أنه أفضل من الصدفة (50%)")
        + (f". على {evidence['companies']} شركة لم تُضبط عليها الدرجة"
           if evidence.get("sample") == "out_of_sample" else "")
        + f". {result['dates']} فترة حتى {result['to']}")


def confidence_lines(companies, trust, evidence, forward):
    """المستويات الخمسة منفصلة، بلا متوسط يجمعها."""

    known = [t for t in trust.values() if t]
    lines = ["", "### نسب الثقة", "", "| المستوى | النسبة | المعنى |", "|---|---|---|"]
    if known:
        average = sum(t.verified for t in known) / len(known)
        compared, agreed = (sum(t.compared for t in known), sum(t.agreed for t in known))
        lines.append(f"| البيانات: تطابق المصدرين | "
                     f"{number(100 * agreed / compared if compared else None, 0, '%')} "
                     f"| حيث يتوفر المصدران معًا ({agreed} من {compared} رقمًا) |")
        lines.append(f"| البيانات: أرقام مؤكدة | {number(average, 0, '%')} "
                     f"| أكدها مصدران أو القوائم الرسمية، من كل الأرقام الأساسية، آخر {QUARTERS} أرباع. "
                     "الباقي أغلبه من مصدر واحد، وليس خطأ مثبتًا |")
    else:
        lines.append("| البيانات | غير مقاس | سجل مقارنة المصادر غير متاح |")

    titles = {"standard": "الشركات العادية", "bank": "البنوك", "insurance": "التأمين"}
    for model in sorted({s.get("analysis_model") or "standard" for s, _, _ in companies},
                        key=list(titles).index):
        lines.append(f"| النموذج: {titles[model]} | {number(model_coverage(model), 0, '%')} "
                     f"| اكتمال البنود. الناقص: {'، '.join(missing_needs(model)) or 'لا شيء'} |")

    value, meaning = signal_text(evidence)
    lines.append(f"| الإشارة | {value} | صواب ترتيب الأفضل بعد 3 أشهر. {meaning} |")
    ranges = sum(v.get("valuation_fair_status") == 0 for _, _, v in companies)
    lines.append(f"| التقييم | {ranges} من {len(companies)} | شركات لها نطاق قيمة تتفق عليه "
                 "طريقتان. لم يثبت أن النطاق يتنبأ بالسعر |")
    lines.append("| التوصية | غير معتمدة | لا يصدر النظام توصية شراء أو بيع |")

    if forward is None:
        lines += ["", "الاختبار الفعلي: لم يبدأ، ينقصه جدول `decision_ledger`."]
    elif forward["accuracy"] is None:
        lines += ["", f"الاختبار الفعلي: {forward['days']} يوم مسجل"
                  + (f" منذ {forward['since']}" if forward["since"] else "")
                  + f". أول نتيجة بعد {HORIZON_DAYS} يومًا."]
    else:
        lines += ["", f"الاختبار الفعلي: صواب الترتيب {percent_range(forward)} "
                  f"من {forward['dates']} تاريخ بدء منذ {forward['since']}."]
    return lines


def valuation_lines(companies):
    """النطاق مع حساسيته، أو سبب غيابه."""

    lines = ["", "### نطاق القيمة التقديري", "",
             "| الشركة | السعر | منخفض | أساسي | مرتفع | موقع السعر "
             "| إذا زاد العائد المطلوب 1% | إذا قل النمو 1% |",
             "|---|---|---|---|---|---|---|---|"]
    absent = {}
    for stock, _, v in companies:
        status, name = v.get("valuation_fair_status"), cell(stock["company_name"])
        if status is None:
            continue
        if status:
            absent.setdefault(REASONS.get(int(status), "غير معروف"), []).append(name)
            continue
        price, low, high = (v.get(f"valuation_{k}") for k in ("price", "fair_low", "fair_high"))
        if None in (price, low, high):
            continue
        place = "أقل من النطاق" if price < low else "أعلى من النطاق" if price > high else "داخله"
        lines.append(
            f"| {name} | {number(price, 2)} | {number(low, 1)} "
            f"| {number(v.get('valuation_fair_base'), 1)} | {number(high, 1)} | {place} "
            f"| {number(v.get('valuation_sensitivity_rate'), 0, '%')} "
            f"| {number(v.get('valuation_sensitivity_growth'), 0, '%')} |")
    lines += [""] + [f"- بلا نطاق، {reason}: {'، '.join(names)}"
                     for reason, names in absent.items()]
    return lines + ["", "تقدير يعتمد على افتراضات، وليس سعرًا مستهدفًا. "
                    "الحساسية للطريقة الذاتية وحدها."]


def advisor_lines(companies):
    """قرار من لم يدخل. قرار من هو داخل يحتاج سعر شرائه، ومكانه الموقع الخاص."""

    table, rows = advisor.load_table(), []
    for stock, _, v in companies:
        total = v.get("advisor_points")
        if total is None:
            continue
        level = advisor.level(total)
        beat = table["levels"][level]["6"]["beat"]
        proven = (table["models"].get(stock.get("analysis_model") or "standard", {}).get("low") or 0) > 0
        rows.append((-total, f"| {cell(stock['company_name'])} | {ENTRY_WORDS[level]} "
                             f"| {f'{beat}%' if proven else 'تجريبي، بلا نسبة'} |"))
    if not rows:
        return []
    return ["", "### القرار لمن لم يدخل", "", "| الشركة | القرار | تفوق على السوق بعد 6 أشهر |",
            "|---|---|---|", *(text for _, text in sorted(rows)), "",
            "النسبة من حالات مشابهة سابقة. التفوق على السوق ليس احتمال الربح، والتنفيذ للمالك وحده."]


def outlook_lines(companies):
    """الأرباع حقائق، والنسب تكرار مقاس، والسعر ثلاثة سيناريوهات."""

    lines = ["", "### التوقع: متفائل أو متحفظ أو سلبي", "",
             "| الشركة | آخر 4 أرباع (الأحدث أولًا) | تحسن ربح الربع القادم | الذي بعده | التوقع "
             "| السعر | 6 أشهر: سلبي | متحفظ | متفائل |",
             "|---|---|---|---|---|---|---|---|---|"]
    for stock, _, v in companies:
        if v.get("outlook_price_6_mid") is None and v.get("outlook_profit_1") is None:
            continue
        found = [v.get(f"outlook_quarter_{i}") for i in range(1, 5)]
        text = "أرباع ناقصة" if None in found else "، ".join(QUARTER_WORDS[int(x)] for x in found)
        lines.append(
            f"| {cell(stock['company_name'])} | {text} "
            f"| {number(v.get('outlook_profit_1'), 0, '%')} "
            f"| {number(v.get('outlook_profit_2'), 0, '%')} "
            f"| {outlook.stance(v.get('outlook_profit_1')) or '—'}"
            f"{'، واثق' if profit_model.is_sure(v.get('outlook_profit_1')) else ''} "
            f"| {number(v.get('valuation_price'), 2)} "
            + "".join(f"| {number(v.get(f'outlook_price_6_{k}'), 1)} "
                      for k in ("low", "mid", "high")) + "|")
    if len(lines) == 5:
        return []
    return lines + ["", f"النسبة: احتمال أن يزيد الربح عن السنة السابقة. \"واثق\" صدق في {profit_model.load_model()['check']['sure_right']:.0f}% من الاختبار، والباقي ترجيح. "
                    "ليست احتمال ارتفاع السهم.",
                    "نطاق السعر من شركات مشابهة: نحو نصف الحالات وقعت داخله."]


def sector_lines(companies):
    lines = []
    for stock, period, v in companies:
        found = [f"{title} {number(v[key], 1, '%')}"
                 for key, title in SECTOR_METRICS.items() if key in v]
        found += [f"{title} {number(value, 1, '%')}"
                  for title, value in official_ratios(stock["symbol"], period).items()]
        if found:
            lines.append(f"- **{cell(stock['company_name'])}** ({period}): {'، '.join(found)}")
    return ["", "### مؤشرات البنوك والتأمين", "", *lines,
            "", "من مصدر واحد، إلا ما كُتب بجانبه (رسمي) فمن القوائم المالية. ولا تدخل في الدرجة."] if lines else []


def price_day(values):
    """تاريخ السعر 2026-12-24، أو None إن لم يُحفظ."""

    text = str(int(values.get("valuation_price_date") or 0))
    return f"{text[:4]}-{text[4:6]}-{text[6:]}" if len(text) == 8 else None


def price_line(companies):
    days = sorted({day for *_, v in companies if (day := price_day(v))})
    if not days:
        return []
    text = days[0] if len(days) == 1 else f"بين {days[0]} و{days[-1]}"
    return ["", f"تاريخ الأسعار: **{text}**. السوق مغلق الجمعة والسبت."]


def annual_lines(companies, histories):
    """مجموع الأرباع مقابل السنوي في Yahoo. histories: {stock_id: read_history()}"""

    if not histories:
        return []
    found = [(stock, row) for stock, *_ in companies
             for row in (histories.get(stock["id"]) or {}).get("annual") or []]
    lines = ["", "### فحص الأرباع القديمة", ""]
    if not found:
        return [*lines, "تعذر الفحص، أو لا توجد سنة مكتملة."]
    wrong = [f for f in found if not f[1]["ok"]]
    lines.append(f"مجموع الأرباع طابق الرقم السنوي في {len(found) - len(wrong)} من {len(found)}. "
                 "هذا لا يثبت أن كل ربع وحده صحيح.")
    if wrong:
        lines += ["", "| الشركة | السنة | البند | مجموع الأرباع (مليون) | السنوي (مليون) | الفرق |",
                  "|---|---|---|---|---|---|"]
    return lines + [
        f"| {cell(stock['company_name'])} | {r['year']} | {r['item']} | {number(r['quarters'] / 1e6, 1)} "
        f"| {number(r['annual'] / 1e6, 1)} | {number(r['gap'], 1, '%')} |" for stock, r in wrong]


def recent_news(since):
    rows = fetch_all(
        lambda: supabase.table("company_news")
        .select("stock_id,published_at,title,source_url,event_type,source_name,external_id"),
        ("stock_id", "source_name", "external_id"),
    )
    return sorted(
        (r for r in rows if r["published_at"] and r["published_at"] >= since.isoformat()),
        key=lambda r: r["published_at"], reverse=True)


def number(value, digits=0, suffix=""):
    return "—" if value is None else f"{value:,.{digits}f}{suffix}"


def cell(text):
    """نص خارجي داخل Markdown: لا يكسر الجدول ولا يحقن HTML أو روابط."""

    text = " ".join(str(text or "").split())
    for char in "\\`*_[]<>|#@":
        text = text.replace(char, " " if char in "`<>@" else "\\" + char)
    return text


def notes(values):
    pe = values.get("valuation_pe")
    percentile = values.get("valuation_pe_percentile")
    found = []
    if values.get("valuation_earnings_yield", 0) < 0:
        found.append("خسارة آخر 12 شهرًا")
    if values.get("decision_score", 0) >= STRONG_SCORE and pe and pe > EXPENSIVE_PE:
        found.append("درجة عالية وسعر مرتفع")
    elif percentile is not None and percentile >= EXPENSIVE_PERCENTILE:
        found.append("أغلى من معظم تاريخها")
    if values.get("data_quality_score", 100) < 70:
        found.append("بيانات ناقصة")
    return "، ".join(found)


def build_report(companies, news, now, trust=None, evidence=None, forward=None, histories=None):
    """companies: [(stock, period, values)]، trust: {stock_id: DataTrust}"""

    trust = trust or {}

    ranked = sorted(
        (c for c in companies if "decision_score" in c[2]),
        key=lambda c: c[2]["decision_score"], reverse=True)
    names = {stock["id"]: stock["company_name"] for stock, _, _ in companies}
    lines = [
        '<div dir="rtl">', "",
        f"## تقرير الأسهم — {now + timedelta(hours=3):%Y-%m-%d %H:%M} بتوقيت الرياض", "",
        "| # | الشركة | الدرجة | الفرصة | المخاطر | السعر | مكرر الربح "
        "| أغلى من تاريخها | القوائم حتى | أرقام مؤكدة | آخر ربع مؤكد | ملاحظة |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for rank, (stock, period, v) in enumerate(ranked, 1):
        checked = trust.get(stock["id"])
        lines.append(
            f"| {rank} | {cell(stock['company_name'])} ({stock['symbol'][:4]}) "
            f"| **{number(v['decision_score'])}** "
            f"| {number(v.get('score_opportunity_score'))} "
            f"| {number(v.get('score_risk_score'))} "
            f"| {number(v.get('valuation_price'), 2)} "
            f"| {number(v.get('valuation_pe'), 1)} "
            f"| {number(v.get('valuation_pe_percentile'), 0, '%')} "
            f"| {period} | {number(checked and checked.verified, 0, '%')} "
            f"| {number(checked and checked.latest_verified, 0, '%')} | {notes(v)} |")

    missing = [cell(s["company_name"]) for s, _, v in companies if "decision_score" not in v]
    if missing:
        lines += ["", f"بلا درجة: {'، '.join(missing)}"]

    lines += price_line(companies)
    lines += valuation_lines(companies)
    lines += advisor_lines(companies)
    lines += outlook_lines(companies)
    lines += sector_lines(companies)
    lines += annual_lines(companies, histories)
    lines += confidence_lines(companies, trust, evidence, forward)
    lines += ["", f"### أحداث آخر {NEWS_DAYS} يومًا", ""]
    if news is None:
        lines.append("تعذر قراءة الأخبار.")
    elif not news:
        lines.append("لا توجد أحداث جوهرية.")
    for item in news or []:
        url = item.get("source_url") or ""
        title = cell(item["title"])
        if url.startswith("https://") and not set(url) & set(" ()<>\"'"):
            title = f"[{title}]({url})"
        lines.append(
            f"- {item['published_at'][:10]} · **{cell(names.get(item['stock_id']))}** · "
            f"{EVENT_NAMES.get(item['event_type'], cell(item['event_type']))}: {title}")

    lines += [
        "",
        "الدرجة تقيس الأرقام المالية فقط، ولا يدخل فيها السعر ولا الأخبار. "
        "ليست توصية شراء أو بيع.",
        "", "</div>", "",
    ]
    return "\n".join(lines)


def run_daily_report():
    now = datetime.now(timezone.utc)
    stocks = (
        supabase.table("stocks").select("id,symbol,company_name,analysis_model")
        .eq("is_active", True).order("id").execute().data or []
    )
    companies = [(stock, *latest_metrics(stock["id"])) for stock in stocks]
    try:
        news = recent_news(now - timedelta(days=NEWS_DAYS))
    except Exception as error:
        print(f"::warning::تعذرت قراءة company_news: {error}", flush=True)
        news = None

    trust = {}
    for stock in stocks:
        try:
            trust[stock["id"]] = data_trust(stock)
        except Exception as error:
            print(f"::warning::تعذرت قراءة statement_checks: {error}", flush=True)
            break

    histories = {}
    try:
        histories = {s["id"]: read_history(supabase, s["id"], s["symbol"]) for s in stocks}
    except Exception as error:   # فحص إضافي: لا يوقف التقرير
        print(f"::warning::تعذر فحص الأرباع القديمة: {error}", flush=True)

    report = build_report(
        companies, news, now, trust, load_evidence(), forward_results()["score"], histories)
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as file:
            file.write(report)
    else:
        print(report)
    print(f"📋 التقرير جاهز: {len(companies)} شركة", flush=True)
    return report


if __name__ == "__main__":
    run_daily_report()
