# Stock Tracker — تحليل مالي للأسهم السعودية

يجلب القوائم المالية والأسعار من Yahoo، يحفظها في Supabase، ثم يحسب المؤشرات
والدرجات والقرار لكل شركة مفعّلة في جدول `stocks`.

## التسلسل اليومي (`.github/workflows/main.yml`)

| # | الملف | الدور |
|---|---|---|
| 1 | `financial_data.py` | جلب القوائم المالية |
| 2 | `financial_metrics.py` / `bank_metrics.py` / `insurance_metrics.py` | المؤشرات |
| 3 | `scoring_engine.py` | الفرصة، الخطر، التحول |
| 4 | `signal_engine.py` / `bank_signal_engine.py` / `insurance_signal_engine.py` | الإشارات |
| 5 | `turning_point_engine.py` | نقاط التحول |
| 6 | `data_quality_engine.py` | جودة البيانات |
| 7 | `decision_engine.py` | القرار النهائي |
| 8 | `validation_engine.py`، `system_audit_engine.py` | تدقيق للقراءة فقط |

`price_data.py` يعمل منفصلًا (`price.yml`) لكل الشركات المفعّلة، أو لسهم واحد
عبر `TICKER_SYMBOL`. الأدوات المشتركة في `common.py`.

## الاختبارات

```bash
pip install -r requirements.txt pytest
python -m pytest -q tests
```

لا تحتاج شبكة ولا أسرار: Supabase وYahoo وهميان (`tests/fakes.py`).

## الإعداد

- أسرار GitHub: `SUPABASE_URL` و`SUPABASE_SECRET_KEY`.
- نفّذ `db/grants.sql` مرة واحدة في Supabase.
- الجداول: `stocks`، `financial_statements`، `financial_metrics`،
  `price_history`، `company_news`.

## حالة الفشل

فشل نصف الشركات أو أكثر في أي مرحلة، أو نتيجة `REVIEW_REQUIRED` في التدقيق،
يجعل الـ workflow أحمر. الفشل الأقل يظهر كتحذير.

## حدود معروفة

- القرار مالي بحت: لا يدخل فيه السعر ولا التقييم (P/E، P/B) ولا الأخبار.
- `backtest_engine.py` يقيس تحسن الأرباح لاحقًا، ولا يقيس عائد السهم.
- GitHub يوقف التشغيل المجدول بعد 60 يومًا بلا نشاط في المستودع.
