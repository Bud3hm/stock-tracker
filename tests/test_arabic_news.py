from datetime import datetime, timedelta, timezone

import pytest

from fakes import FakeSupabase, stock

NOW = datetime(2026, 12, 25, 12, tzinfo=timezone.utc)


@pytest.fixture
def news(load):
    return load(FakeSupabase([stock(1, "1320.SR")]))("arabic_news")


@pytest.mark.parametrize("symbol,title,expected", [
    ("1320.SR", "أنابيب السعودية تفوز بعقد لتوريد أنابيب صلب لأرامكو بقيمة 174 مليون ريال", "contract_award"),
    ("4002.SR", "هيئة السوق توافق على زيادة رأس مال \"المواساة\" إلى 2 مليار ريال", "capital_action"),
    ("7010.SR", "الخارجية السعودية توقّع عقداً مع stc لتعزيز منظومتها الرقمية", "contract_award"),
    ("1211.SR", "«معادن» تحصل على أول قرض دولي مشترك لتسريع مشروعات النمو", "financing_debt"),
    # ليست خبرًا عن الشركة
    ("2222.SR", "أنابيب السعودية تفوز بعقد لتوريد أنابيب صلب لأرامكو بقيمة 174 مليون ريال", None),
    ("2222.SR", "الأرباح المجمعة للسوق السعودي ترتفع إلى 48.8 مليار ريال (باستثناء أرامكو) خلال الربع الثاني 2026", None),
    ("2222.SR", "«فيتش» تتوقع ارتفاع أرباح «أرامكو» إلى 260 مليار دولار في 2026", None),
    ("1320.SR", "العربية للأنابيب السعودية توقع عقداً مع أرامكو بقيمة 133 مليون ريال", None),
    ("1211.SR", "الصين تدرس حظر تصدير المعادن النادرة ردا على واشنطن", None),
    ("7203.SR", "مصر تمنح رخصة ذهبية لمشروع علم الروم بنحو 30 مليار دولار", None),
    ("1810.SR", "سيرا للتعليم تقرر توزيع أرباح على المساهمين", None),
    ("1831.SR", "أهم مهارة ذكاء اصطناعي تطلبها الشركات", None),
    # حركة سعر أو رأي أو خبر قديم
    ("4250.SR", "سهم \"جبل عمر\" يتراجع بعد 8 جلسات من المكاسب", None),
    ("4190.SR", "الأول كابيتال تحدد توصيتها تجاه سهم جرير وتحدد قيمته العادلة", None),
    ("1320.SR", "\"أنابيب السعودية\" تسجل خسائر بـ 168.7مليون بنهاية العام 2018", None),
])
def test_classification(news, symbol, title, expected):
    event = news.classify(symbol, title, NOW)
    assert (event[0] if event else None) == expected


def item(title, publisher, days):
    return {"title": title, "publisher": publisher, "url": "https://x", "published": NOW - timedelta(days=days)}


def test_same_event_once_from_best_source_and_archive_source_ignored(news):
    events = news.select_events("1320.SR", [
        item("\"أنابيب السعودية\" تفوز بعقد مع \"أرامكو\"", "العربية", 2),
        item("أنابيب السعودية تفوز بعقد لتوريد أنابيب صلب", "Argaam", 2),
        item("أنابيب السعودية تفوز بعقد توريد", "صحيفة مال", 9),
        item("أنابيب السعودية توقع عقدا جديدا", "Argaam", 40),
    ], NOW)
    assert [e["publisher"] for e in events] == ["Argaam"]


def test_saving_twice_does_not_duplicate(news):
    events = news.select_events("1320.SR", [item("أنابيب السعودية تفوز بعقد", "Argaam", 1)], NOW)
    news.save(1, events)
    news.save(1, events)
    assert len(news.supabase.tables["company_news"]) == 1


def test_every_active_company_has_a_name(news):
    assert len(news.COMPANIES) == 21


def test_report(load):
    db = FakeSupabase([stock(1, "2082.SR"), stock(2, "4011.SR"), stock(3, "7203.SR")])

    def metric(stock_id, name, value, period="2026-09-30"):
        return {"stock_id": stock_id, "metric_name": name, "metric_value": value, "period_end": period}

    db.tables["financial_metrics"] = [
        metric(1, "decision_score", 10, "2026-06-30"),
        metric(1, "decision_score", 97), metric(1, "valuation_pe", 67.8),
        metric(2, "decision_score", 23), metric(2, "valuation_earnings_yield", -3),
    ]
    now = datetime.now(timezone.utc).isoformat()
    db.tables["company_news"] = [{
        "stock_id": 1, "published_at": now, "title": "عقد | [x](javascript:1) <b>", "event_type": "contract_award",
        "source_url": "javascript:alert(1)", "source_name": "s", "external_id": "1"}]
    report = load(db)("daily_report").run_daily_report()
    rows = [line for line in report.splitlines() if line.startswith("| ")]
    assert "2082" in rows[1] and "**97**" in rows[1] and "سعر مرتفع" in rows[1]
    assert "خسارة" in rows[2]
    assert "بلا درجة: 7203.SR" in report
    assert "<b>" not in report and "(javascript:alert" not in report


def test_report_survives_missing_news_table(load):
    db = FakeSupabase([stock(1, "2082.SR")])
    db.denied.add(("select", "company_news"))
    assert "تعذر قراءة الأخبار" in load(db)("daily_report").run_daily_report()
