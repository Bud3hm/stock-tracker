# Stock Tracker — تحليل مالي للأسهم السعودية

يجلب القوائم المالية والأسعار من Yahoo، يحفظها في Supabase، ثم يحسب المؤشرات
والدرجات والقرار لكل شركة مفعّلة في جدول `stocks`.

## التسلسل اليومي (`.github/workflows/main.yml`)

| # | الملف | الدور |
|---|---|---|
| 1 | `financial_data.py` | جلب القوائم من Yahoo وStockAnalysis ومقارنتها وحفظ الرقم المعتمد |
| 2 | `financial_metrics.py` / `bank_metrics.py` / `insurance_metrics.py` | المؤشرات |
| 3 | `scoring_engine.py` | الفرصة، الخطر، التحول |
| 4 | `signal_engine.py` / `bank_signal_engine.py` / `insurance_signal_engine.py` | الإشارات |
| 5 | `turning_point_engine.py` | نقاط التحول |
| 6 | `data_quality_engine.py` | جودة البيانات |
| 7 | `decision_engine.py` | القرار النهائي |
| 8 | `validation_engine.py`، `system_audit_engine.py` | تدقيق للقراءة فقط |
| 9 | `valuation_engine.py`، `arabic_news.py` | المكررات والأخبار، للعرض فقط |
| 9ب | `outlook.py` | التوقع: متفائل أو متحفظ أو سلبي، بنسب مقاسة |
| 9ج | `advisor.py` | قرار الدخول والتخفيف بنسبة مقاسة |
| 10 | `forward_test.py` | سجل الاختبار الفعلي: درجة اليوم وسعرها |
| 11 | `daily_report.py` | التقرير اليومي ونسب الثقة (`confidence.py`) |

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
- نفّذ `db/grants.sql` و`db/statement_checks.sql` و`db/score_snapshots.sql` و`db/decision_ledger.sql` مرة واحدة في Supabase.
- الجداول: `stocks`، `financial_statements`، `financial_metrics`،
  `price_history`، `company_news`.

## نطاق الشركات

مرحلة التجربة: شركة واحدة تمثل كل قطاع، ولا تضاف شركة ثانية من نفس القطاع.
الصناديق وصناديق الريت (REIT) خارج نطاق المشروع نهائيًا، ولا تضاف.

## كيف يُعتمد الرقم

1. إفصاح رسمي مُدخل في `official_statements.csv` (بالريال كاملًا، ورابط الإفصاح إلزامي).
2. اتفاق المصدرين بفرق لا يتجاوز 1%.
3. عند الخلاف: المصدر المتسق حسابيًا (معادلات القوائم، ومجموع الأرباع = السنة).
4. مصدر وحيد، أو بند مشتق من نفس المصدر (الإيرادات = مجمل الربح + التكلفة).

إذا اختلف المصدران بنسبة ثابتة في السلسلة كلها فالتعريف مختلف، وتؤخذ من مصدر واحد.
وما لا يُحسم يُحفظ من Yahoo بحالة `unresolved` في جدول `statement_checks`.

## حالة الفشل

فشل نصف الشركات أو أكثر في أي مرحلة، أو نتيجة `REVIEW_REQUIRED` في التدقيق،
يجعل الـ workflow أحمر. الفشل الأقل يظهر كتحذير.

## حدود معروفة

- القرار مالي بحت: السعر والتقييم والأخبار تُعرض في التقرير ولا تدخل في الدرجة.
- `backtest_engine.py` يقيس تحسن الأرباح لاحقًا، ولا يقيس عائد السهم.
- GitHub يوقف التشغيل المجدول بعد 60 يومًا بلا نشاط في المستودع.

## التقييم السعري

`valuation_engine.py` يحسب مكرر الربح والقيمة الدفترية وموقع المكرر من تاريخ الشركة (5 سنوات).
للعرض فقط ولا يغير درجة القرار. عدد الأسهم مقدّر من الربح ÷ ربحية السهم، فالمكررات تقريبية.

## الأخبار والتقرير اليومي

- `arabic_news.py`: أحداث جوهرية بالعربية من ناشرين محددين، تُحفظ في `company_news`.
  «صحيفة مال» مستبعدة لأن Google يعيد أرشيفها القديم بتاريخ جديد.
  عند إضافة شركة أضف نمط اسمها في `COMPANIES`.
- `daily_report.py`: الترتيب والتقييم والأخبار في صفحة تشغيل Financial Data Pipeline على GitHub.
