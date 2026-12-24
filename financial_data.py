import os
import time
import requests
from collections import Counter
from datetime import datetime
from zoneinfo import ZoneInfo
from supabase import create_client

from common import fetch_all, finish_run
from statement_reconciler import completeness, derive_missing, reconcile
from statement_sources import fetch_stockanalysis, load_official


# ============================================================
# الإعدادات العامة
# ============================================================

RIYADH_TZ = ZoneInfo("Asia/Riyadh")

SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_SECRET_KEY = os.environ.get("SUPABASE_SECRET_KEY")

BASE_URL = "https://query1.finance.yahoo.com"
SOURCE_NAME = "yahoo"

# بداية التاريخ: 2020-01-01
FINANCIAL_PERIOD_START = 1577836800

# مهلة بين الشركات لتقليل ضغط الطلبات على Yahoo
REQUEST_DELAY_BETWEEN_COMPANIES = 1.0

# عدد السجلات في كل دفعة حفظ إلى Supabase
UPSERT_BATCH_SIZE = 250


supabase = create_client(
    SUPABASE_URL,
    SUPABASE_SECRET_KEY
)


HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 "
        "(Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 "
        "(KHTML, like Gecko) "
        "Chrome/131.0 Safari/537.36"
    )
}


# ============================================================
# أنواع البيانات المالية
# سنوي + ربعي
# ============================================================

INCOME_STATEMENT_TYPES = [

    # سنوي
    "annualTotalRevenue",
    "annualCostOfRevenue",
    "annualGrossProfit",
    "annualOperatingIncome",
    "annualPretaxIncome",
    "annualTaxProvision",
    "annualNetIncome",
    "annualBasicEPS",
    "annualDilutedEPS",

    # ربعي
    "quarterlyTotalRevenue",
    "quarterlyCostOfRevenue",
    "quarterlyGrossProfit",
    "quarterlyOperatingIncome",
    "quarterlyPretaxIncome",
    "quarterlyTaxProvision",
    "quarterlyNetIncome",
    "quarterlyBasicEPS",
    "quarterlyDilutedEPS"
]


BALANCE_SHEET_TYPES = [

    # سنوي
    "annualTotalAssets",
    "annualCurrentAssets",
    "annualCashCashEquivalentsAndShortTermInvestments",
    "annualAccountsReceivable",
    "annualInventory",
    "annualTotalLiabilitiesNetMinorityInterest",
    "annualCurrentLiabilities",
    "annualTotalDebt",
    "annualShortTermDebt",
    "annualLongTermDebt",
    "annualStockholdersEquity",
    "annualRetainedEarnings",

    # ربعي
    "quarterlyTotalAssets",
    "quarterlyCurrentAssets",
    "quarterlyCashCashEquivalentsAndShortTermInvestments",
    "quarterlyAccountsReceivable",
    "quarterlyInventory",
    "quarterlyTotalLiabilitiesNetMinorityInterest",
    "quarterlyCurrentLiabilities",
    "quarterlyTotalDebt",
    "quarterlyShortTermDebt",
    "quarterlyLongTermDebt",
    "quarterlyStockholdersEquity",
    "quarterlyRetainedEarnings"
]


CASH_FLOW_TYPES = [

    # سنوي
    "annualOperatingCashFlow",
    "annualInvestingCashFlow",
    "annualFinancingCashFlow",
    "annualCapitalExpenditure",
    "annualFreeCashFlow",

    # ربعي
    "quarterlyOperatingCashFlow",
    "quarterlyInvestingCashFlow",
    "quarterlyFinancingCashFlow",
    "quarterlyCapitalExpenditure",
    "quarterlyFreeCashFlow"
]


FINANCIAL_GROUPS = [

    {
        "name": "income_statement",
        "title": "📊 قائمة الدخل",
        "types": INCOME_STATEMENT_TYPES
    },

    {
        "name": "balance_sheet",
        "title": "🏦 الميزانية العمومية",
        "types": BALANCE_SHEET_TYPES
    },

    {
        "name": "cash_flow",
        "title": "💵 التدفقات النقدية",
        "types": CASH_FLOW_TYPES
    }
]


# ============================================================
# الاتصال بـ Yahoo
# ============================================================

def yahoo_request(endpoint, retries=3):

    url = f"{BASE_URL}{endpoint}"

    last_error = None

    for attempt in range(1, retries + 1):

        try:

            response = requests.get(
                url,
                headers=HEADERS,
                timeout=20
            )

            print(
                f"HTTP {response.status_code} "
                f"| attempt {attempt}/{retries}",
                flush=True
            )

            if response.status_code == 429:

                last_error = RuntimeError(
                    "Yahoo Rate Limit (HTTP 429)"
                )

                wait_seconds = attempt * 5

                print(
                    f"🟠 Yahoo Rate Limit - "
                    f"انتظار {wait_seconds} ثوانٍ",
                    flush=True
                )

                time.sleep(wait_seconds)

                continue

            response.raise_for_status()

            return response.json()

        except Exception as e:

            last_error = e

            if attempt < retries:

                wait_seconds = attempt * 2

                print(
                    f"🟠 إعادة المحاولة بعد "
                    f"{wait_seconds} ثانية...",
                    flush=True
                )

                time.sleep(wait_seconds)

    raise last_error


# ============================================================
# أدوات مساعدة
# ============================================================

def safe_value(value):

    if value is None:
        return None

    if isinstance(value, dict):

        if "raw" in value:
            return value["raw"]

        if "fmt" in value:
            return value["fmt"]

    return value


def extract_reported_value(record):

    if not isinstance(record, dict):
        return None

    reported = record.get("reportedValue")

    if not isinstance(reported, dict):
        return None

    if reported.get("raw") is not None:
        return reported.get("raw")

    if reported.get("fmt") is not None:
        return reported.get("fmt")

    return None


def print_section(title):

    print(
        "\n" + "=" * 80,
        flush=True
    )

    print(
        title,
        flush=True
    )

    print(
        "=" * 80,
        flush=True
    )


# ============================================================
# جلب الشركات المفعلة
# ============================================================

def get_active_stocks():

    response = (
        supabase
        .table("stocks")
        .select(
            "id,"
            "symbol,"
            "company_name,"
            "sector,"
            "analysis_model,"
            "priority,"
            "data_status"
        )
        .eq("is_active", True)
        .order("priority", desc=True)
        .order("id")
        .execute()
    )

    return response.data or []


# ============================================================
# تحديث حالة بيانات الشركة
# ============================================================

def update_stock_status(
    stock_id,
    status
):

    try:

        (
            supabase
            .table("stocks")
            .update({
                "data_status": status,
                "updated_at": datetime.now(RIYADH_TZ).isoformat()
            })
            .eq("id", stock_id)
            .execute()
        )

    except Exception as e:

        print(
            f"🟠 تعذر تحديث data_status "
            f"لـ stock_id={stock_id}: {e}",
            flush=True
        )


# ============================================================
# استخراج سجلات Timeseries
# ============================================================

def extract_timeseries_rows(
    result,
    stock_id,
    requested_symbol
):

    rows = []

    if not isinstance(result, list):
        return rows

    for item in result:

        if not isinstance(item, dict):
            continue

        meta = item.get("meta", {})

        yahoo_symbol = requested_symbol

        if isinstance(meta, dict):

            meta_symbol = meta.get("symbol")

            if (
                isinstance(meta_symbol, list)
                and meta_symbol
            ):
                yahoo_symbol = meta_symbol[0]

            elif isinstance(meta_symbol, str):
                yahoo_symbol = meta_symbol

        if yahoo_symbol != requested_symbol:

            print(
                f"🔴 تجاهل بيانات رمز مختلف: "
                f"{yahoo_symbol} بدل {requested_symbol}",
                flush=True
            )

            continue

        for metric, values in item.items():

            if metric in (
                "meta",
                "timestamp"
            ):
                continue

            if not isinstance(values, list):
                continue

            for record in values:

                if not isinstance(record, dict):
                    continue

                period_end = record.get("asOfDate")

                period_type = (
                    record.get("periodType")
                    or "unknown"
                )

                currency = (
                    record.get("currencyCode")
                    or "SAR"
                )

                value = extract_reported_value(
                    record
                )

                if (
                    value is None
                    or not period_end
                ):
                    continue

                rows.append({
                    "stock_id": stock_id,
                    "metric": metric,
                    "period_end": period_end,
                    "period_type": period_type,
                    "value": value,
                    "currency": currency,
                    "source": SOURCE_NAME
                })

    return rows


# ============================================================
# حفظ البيانات دفعات
# ============================================================

def save_financial_rows(rows):

    if not rows:
        return 0

    saved = 0

    for start in range(
        0,
        len(rows),
        UPSERT_BATCH_SIZE
    ):

        batch = rows[
            start:
            start + UPSERT_BATCH_SIZE
        ]

        (
            supabase
            .table("financial_statements")
            .upsert(
                batch,
                on_conflict=(
                    "stock_id,"
                    "metric,"
                    "period_end,"
                    "period_type"
                )
            )
            .execute()
        )

        saved += len(batch)

    return saved


# ============================================================
# جلب مجموعة مالية واحدة
# ============================================================

def fetch_financial_group(
    stock_id,
    symbol,
    group
):

    period_end = int(
        datetime.now().timestamp()
    )

    endpoint = (
        f"/ws/fundamentals-timeseries/"
        f"v1/finance/timeseries/"
        f"{symbol}"
        f"?symbol={symbol}"
        f"&type={','.join(group['types'])}"
        f"&period1={FINANCIAL_PERIOD_START}"
        f"&period2={period_end}"
    )

    print_section(
        f"{group['title']} | {symbol}"
    )

    data = yahoo_request(
        endpoint
    )

    timeseries = data.get(
        "timeseries",
        {}
    )

    if not isinstance(
        timeseries,
        dict
    ):

        raise ValueError(
            "بنية timeseries غير متوقعة"
        )

    result = timeseries.get(
        "result",
        []
    )

    rows = extract_timeseries_rows(
        result=result,
        stock_id=stock_id,
        requested_symbol=symbol
    )

    print(
        f"📥 {symbol} | "
        f"{group['name']} | "
        f"Yahoo أعاد {len(rows)} سجل",
        flush=True
    )

    return rows


# ============================================================
# مقارنة المصادر واعتماد الرقم الأدق
# ============================================================

PERIOD_PREFIX = {"12M": "annual", "3M": "quarterly"}


def to_source_values(rows):
    """صفوف financial_statements -> {(period_type, period_end, item): value}."""

    values = {}

    for row in rows:

        prefix = PERIOD_PREFIX.get(row["period_type"])

        if prefix and row["metric"].startswith(prefix):

            key = (
                row["period_type"],
                str(row["period_end"]),
                row["metric"][len(prefix):]
            )

            values[key] = float(row["value"])

    return values


def get_stored_rows(stock_id):

    return fetch_all(
        lambda: (
            supabase
            .table("financial_statements")
            .select("metric,period_end,period_type,value,source")
            .eq("stock_id", stock_id)
        ),
        order_by=("metric", "period_end", "period_type")
    )


def get_check_history(stock_id):
    """آخر ما قاله كل مصدر، حتى الرقم الذي لم يُعتمد. None = الجدول غير متاح."""

    try:

        return fetch_all(
            lambda: (
                supabase
                .table("statement_checks")
                .select(
                    "item,period_end,period_type,"
                    "yahoo_value,stockanalysis_value,source,derived"
                )
                .eq("stock_id", stock_id)
            ),
            order_by=("item", "period_end", "period_type")
        )

    except Exception as e:

        print(
            f"::warning::جدول statement_checks غير متاح "
            f"(هل نُفذ db/statement_checks.sql؟): {e}",
            flush=True
        )

        return None


def reconcile_stock(symbol, stored, history, yahoo_rows, second_values):
    """
    المخزن سابقًا يكمل ما توقف المصدر عن إرساله اليوم،
    والجديد من نفس المصدر يغلب المخزن دائمًا.
    """

    fresh = {
        "yahoo": to_source_values(yahoo_rows),
        "stockanalysis": second_values
    }

    # الرقم المشتق يُعاد اشتقاقه من مكوناته بدل تحميله كأنه رقم منشور
    was_derived = {
        (row["source"], row["period_type"], str(row["period_end"]), row["item"])
        for row in history or []
        if row.get("derived")
    }

    sources, derived = {}, {}

    for name, values in fresh.items():

        merged = {
            (row["period_type"], str(row["period_end"]), row["item"]):
                float(row[f"{name}_value"])
            for row in history or []
            if row.get(f"{name}_value") is not None
        }

        merged.update(to_source_values(
            row for row in stored
            if row.get("source") == name
        ))

        merged = {
            key: value for key, value in merged.items()
            if (name, *key) not in was_derived
        }

        merged.update(values)

        sources[name], derived[name] = derive_missing(merged)

        # بلا سجل لا نعرف إن كان المخزن مشتقًا، فلا يعد دليلًا
        if history is None:
            derived[name] |= set(merged) - set(values)

    sources["official"] = load_official(symbol)

    return reconcile(sources, derived)


def build_statement_rows(stock_id, decisions):

    return [
        {
            "stock_id": stock_id,
            "metric": (
                PERIOD_PREFIX[decision["period_type"]]
                + decision["item"]
            ),
            "period_end": decision["period_end"],
            "period_type": decision["period_type"],
            "value": decision["value"],
            "currency": "SAR",
            "source": decision["source"]
        }
        for decision in decisions
        if decision["value"] is not None
    ]


def keep_unbacked_values(rows, stored):
    """
    بلا سجل مقارنة لا توجد نسخة من الرقم القديم،
    فلا يُستبدل رقم مخزن برقم من مصدر آخر. الإضافات الجديدة تُحفظ.
    """

    old_source = {
        (row["metric"], str(row["period_end"]), row["period_type"]):
            row.get("source")
        for row in stored
    }

    return [
        row for row in rows
        if old_source.get(
            (row["metric"], row["period_end"], row["period_type"]),
            row["source"]
        ) == row["source"]
    ]


def save_statement_checks(stock_id, decisions):
    """يعيد True عند النجاح. سجل المقارنة: قيمة كل مصدر وما اعتمد ولماذا (db/statement_checks.sql)."""

    checked_at = datetime.now(RIYADH_TZ).isoformat()

    rows = [
        {
            **decision,
            "stock_id": stock_id,
            "checked_at": checked_at
        }
        for decision in decisions
    ]

    try:

        for start in range(0, len(rows), UPSERT_BATCH_SIZE):

            (
                supabase
                .table("statement_checks")
                .upsert(
                    rows[start:start + UPSERT_BATCH_SIZE],
                    on_conflict="stock_id,item,period_end,period_type"
                )
                .execute()
            )

        return True

    except Exception as e:

        print(
            f"::warning::تعذر حفظ سجل المقارنة: {e}",
            flush=True
        )

        return False


def print_reconciliation(symbol, decisions, report):

    counts = Counter(
        decision["status"]
        for decision in decisions
    )

    print(
        f"⚖️ {symbol} | "
        + " | ".join(
            f"{name}={count}"
            for name, count in sorted(counts.items())
        ),
        flush=True
    )

    print(
        f"📅 {symbol} | آخر ربع: {report['latest']} "
        f"| المتوقع: {report['expected']} "
        f"| {'متأخر' if report['late'] else 'محدث'} "
        f"| بنود ناقصة: {', '.join(report['missing']) or 'لا يوجد'}",
        flush=True
    )

    for decision in decisions:

        if decision["status"] in ("unresolved", "arbitrated"):

            print(
                f"   {decision['status']} | "
                f"{decision['item']} {decision['period_type']} "
                f"{decision['period_end']} | "
                f"Yahoo={decision['yahoo_value']:,.2f} | "
                f"StockAnalysis={decision['stockanalysis_value']:,.2f} | "
                f"المعتمد={decision['source']}",
                flush=True
            )


# ============================================================
# معالجة شركة واحدة
# ============================================================

def process_stock(stock):

    stock_id = stock["id"]
    symbol = stock["symbol"]

    company_name = (
        stock.get("company_name")
        or symbol
    )

    analysis_model = (
        stock.get("analysis_model")
        or "standard"
    )

    print(
        "\n\n" + "#" * 80,
        flush=True
    )

    print(
        f"🏢 {company_name}",
        flush=True
    )

    print(
        f"📌 Symbol: {symbol}",
        flush=True
    )

    print(
        f"🧠 Analysis Model: "
        f"{analysis_model}",
        flush=True
    )

    print(
        "#" * 80,
        flush=True
    )

    yahoo_rows = []
    source_errors = []

    for group in FINANCIAL_GROUPS:

        try:

            rows = fetch_financial_group(
                stock_id=stock_id,
                symbol=symbol,
                group=group
            )

            if not rows:
                source_errors.append(f"yahoo {group['name']}: لا سجلات")

            yahoo_rows.extend(rows)

        except Exception as e:

            source_errors.append(
                f"yahoo {group['name']}: {type(e).__name__}: {e}"
            )

    second_values, second_errors = fetch_stockanalysis(symbol)

    source_errors.extend(
        f"stockanalysis {error}"
        for error in second_errors
    )

    print(
        f"📥 {symbol} | StockAnalysis أعاد {len(second_values)} سجل",
        flush=True
    )

    for error in source_errors:
        print(f"🟠 {symbol} | {error}", flush=True)

    # لا بيانات جديدة من أي مصدر = فشل، حتى لو كان المخزن موجودًا
    if yahoo_rows or second_values:

        stored = get_stored_rows(stock_id)
        history = get_check_history(stock_id)

        decisions = reconcile_stock(
            symbol,
            stored,
            history,
            yahoo_rows,
            second_values
        )

        rows = build_statement_rows(stock_id, decisions)

        # السجل أولًا: هو النسخة الاحتياطية لكل رقم سيُستبدل
        if history is None or not save_statement_checks(stock_id, decisions):
            rows = keep_unbacked_values(rows, stored)

        total_records = save_financial_rows(rows)

        report = completeness(
            decisions,
            analysis_model,
            datetime.now(RIYADH_TZ).date()
        )

        print_reconciliation(symbol, decisions, report)

        status = (
            "partial"
            if report["late"] or report["missing"]
            else "ready"
        )

    else:

        total_records = 0
        report = None
        status = "error"

    update_stock_status(
        stock_id,
        status
    )

    print(
        "\n"
        f"📊 نتيجة {company_name}: "
        f"{status.upper()}",
        flush=True
    )

    print(
        f"💾 إجمالي السجلات المعالجة: "
        f"{total_records}",
        flush=True
    )

    return {
        "stock_id": stock_id,
        "symbol": symbol,
        "company_name": company_name,
        "analysis_model": analysis_model,
        "status": status,
        "records": total_records,
        "report": report,
        "source_errors": len(source_errors)
    }


# ============================================================
# تشغيل جميع الشركات
# ============================================================

def run_financial_pipeline():

    now = datetime.now(
        RIYADH_TZ
    ).strftime(
        "%Y-%m-%d %H:%M:%S"
    )

    stocks = get_active_stocks()

    print(
        "\n\n" + "#" * 80,
        flush=True
    )

    print(
        "🚀 MULTI-COMPANY FINANCIAL PIPELINE",
        flush=True
    )

    print(
        f"🕐 وقت التشغيل: "
        f"{now} بتوقيت الرياض",
        flush=True
    )

    print(
        f"🏢 عدد الشركات المفعلة: "
        f"{len(stocks)}",
        flush=True
    )

    print(
        "📊 الوضع: سنوي + ربعي",
        flush=True
    )

    print(
        "#" * 80,
        flush=True
    )

    if not stocks:

        print(
            "🔴 لا توجد شركات مفعلة "
            "في جدول stocks",
            flush=True
        )

        finish_run("financial_data", [])

    results = []

    for index, stock in enumerate(
        stocks,
        start=1
    ):

        print(
            f"\n\n🚦 الشركة "
            f"{index}/{len(stocks)}",
            flush=True
        )

        try:

            result = process_stock(
                stock
            )

            results.append(
                result
            )

        except Exception as e:

            update_stock_status(
                stock["id"],
                "error"
            )

            results.append({
                "stock_id": stock["id"],
                "symbol": stock["symbol"],
                "company_name": (
                    stock.get("company_name")
                    or stock["symbol"]
                ),
                "analysis_model": (
                    stock.get("analysis_model")
                    or "standard"
                ),
                "status": "error",
                "records": 0,
                "report": None,
                "source_errors": 0
            })

            print(
                f"🔴 فشل عام في "
                f"{stock['symbol']}: {e}",
                flush=True
            )

        if index < len(stocks):

            time.sleep(
                REQUEST_DELAY_BETWEEN_COMPANIES
            )

    # ========================================================
    # الملخص النهائي
    # ========================================================

    ready_count = sum(
        1
        for result in results
        if result["status"] == "ready"
    )

    partial_count = sum(
        1
        for result in results
        if result["status"] == "partial"
    )

    error_count = sum(
        1
        for result in results
        if result["status"] == "error"
    )

    total_records = sum(
        result["records"]
        for result in results
    )

    print(
        "\n\n" + "=" * 80,
        flush=True
    )

    print(
        "📊 FINAL FINANCIAL PIPELINE SUMMARY",
        flush=True
    )

    print(
        "=" * 80,
        flush=True
    )

    print(
        f"🏢 Total Companies: "
        f"{len(results)}",
        flush=True
    )

    print(
        f"🟢 Ready: "
        f"{ready_count}",
        flush=True
    )

    print(
        f"🟠 Partial: "
        f"{partial_count}",
        flush=True
    )

    print(
        f"🔴 Error: "
        f"{error_count}",
        flush=True
    )

    print(
        f"💾 Total Records Processed: "
        f"{total_records}",
        flush=True
    )

    print(
        "\n📋 تفاصيل الشركات:",
        flush=True
    )

    for result in results:

        print(
            f"{result['symbol']} | "
            f"{result['company_name']} | "
            f"{result['analysis_model']} | "
            f"{result['status']} | "
            f"{result['records']} records",
            flush=True
        )

        report = result["report"]

        if report and (report["late"] or report["missing"] or report["unresolved"]):

            print(
                f"   ↳ آخر ربع {report['latest']}"
                f"{' (متأخر)' if report['late'] else ''}"
                f" | ناقص: {', '.join(report['missing']) or '-'}"
                f" | خلافات غير محسومة: {len(report['unresolved'])}",
                flush=True
            )

    print(
        "=" * 80,
        flush=True
    )

    finish_run(
        "financial_data",
        results
    )


# ============================================================
# توافق مع الاسم القديم
# ============================================================

def run_financial_test():

    run_financial_pipeline()


# ============================================================
# التشغيل
# ============================================================

if __name__ == "__main__":

    run_financial_pipeline()
