"""أدوات مشتركة بين المحركات: جلب كامل، نسب مالية آمنة، تجاور الأرباع، حالة الخروج."""

import sys
from datetime import datetime


# ============================================================
# جلب كل الصفوف من Supabase
# ============================================================

# PostgREST يقطع أي رد عند 1000 صف بدون أي خطأ.
PAGE_SIZE = 1000


def fetch_all(build_query, order_by):
    """
    build_query: دالة تعيد Query جديدًا (قبل execute).
    order_by: أعمدة تحدد الصف بشكل فريد، وبدونها قد تتكرر
    أو تضيع صفوف بين الصفحات.
    """
    rows = []

    while True:

        query = build_query()

        for column in order_by:
            query = query.order(column)

        page = (
            query
            .range(len(rows), len(rows) + PAGE_SIZE - 1)
            .execute()
            .data
            or []
        )

        rows.extend(page)

        if len(page) < PAGE_SIZE:
            return rows


# ============================================================
# نسب مالية لا تنقلب إشارتها عند الخسارة
# ============================================================

def cash_conversion_ratio(operating_cash_flow, net_income):
    """
    OCF / Net Income له معنى فقط عندما توجد أرباح.

    خسارة + حرق نقد  -> 0.0 (وليس نسبة موجبة "ممتازة")
    خسارة + نقد موجب -> None (النسبة غير معرّفة)
    """
    if operating_cash_flow is None or net_income is None:
        return None

    if net_income > 0:
        return operating_cash_flow / net_income

    if operating_cash_flow < 0:
        return 0.0

    return None


def return_on_equity(net_income, equity):
    """خسارة ÷ حقوق ملكية سالبة تعطي ROE موجبًا كاذبًا، لذلك None."""
    if net_income is None or equity is None or equity <= 0:
        return None

    return (net_income / equity) * 100


# مؤشرات النقد: 12 شهرًا أولًا، والربع بديل عند قصر التاريخ
SMOOTHED_CASH = {
    "q_ocf_growth_yoy": "ttm_ocf_growth_yoy",
    "q_fcf_growth_yoy": "ttm_fcf_growth_yoy",
    "q_cash_conversion": "ttm_cash_conversion",
}


def smoothed_cash(metrics, name):
    value = metrics.get(SMOOTHED_CASH[name])
    return metrics.get(name) if value is None else value


# ============================================================
# تجاور الأرباع
# ============================================================

MIN_QUARTER_GAP_DAYS = 75
MAX_QUARTER_GAP_DAYS = 105


def is_next_quarter(previous_period, current_period):

    gap = (
        datetime.strptime(str(current_period), "%Y-%m-%d")
        - datetime.strptime(str(previous_period), "%Y-%m-%d")
    ).days

    return MIN_QUARTER_GAP_DAYS <= gap <= MAX_QUARTER_GAP_DAYS


def consecutive_tail(periods):
    """أطول ذيل متصل من الأرباع ينتهي بآخر فترة."""
    if not periods:
        return []

    tail = [periods[-1]]

    for period in reversed(periods[:-1]):

        if not is_next_quarter(period, tail[0]):
            break

        tail.insert(0, period)

    return tail


# ============================================================
# حالة الخروج: لا نخفي الفشل خلف workflow أخضر
# ============================================================

MAX_FAILURE_RATIO = 0.5


def finish_run(engine, results, allow_empty=False):
    """
    أي فشل يظهر كتحذير في GitHub Actions،
    وفشل نصف الشركات أو أكثر يوقف السلسلة.
    """
    total = len(results)

    failed = [
        str(result.get("symbol"))
        for result in results
        if str(result.get("status")).lower() == "error"
    ]

    if total == 0:

        if allow_empty:
            return

        print(f"::error::{engine}: لا توجد شركات للمعالجة", flush=True)
        sys.exit(1)

    if not failed:
        return

    message = f"{engine}: فشل {len(failed)}/{total}: {', '.join(failed)}"

    if len(failed) / total >= MAX_FAILURE_RATIO:
        print(f"::error::{message}", flush=True)
        sys.exit(1)

    print(f"::warning::{message}", flush=True)
