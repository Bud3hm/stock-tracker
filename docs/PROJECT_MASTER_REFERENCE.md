# المرجع الرئيسي: Saudi Stock Monitor

> بُني من فحص المستودع في 2026-12-26 عند `1c53d7d`. الملف السابق `Saudi_Stock_Monitor_Project_Master_Reference.md` **غير موجود** في المستودع ولا في تاريخه. إذا كان لدى المالك، يُدمج هنا دون حذف ما ثبت.

## الهدف
تحليل الشركات السعودية وتقييمها، ومتابعة المحافظ، ودعم القرار الاستثماري. القرار والتنفيذ للمالك.

## البنية الفعلية
Python على GitHub Actions، وقاعدة Supabase (PostgreSQL عبر PostgREST). لا خادم دائم. موقع خاص جاهز وغير منشور (`docs/SITE.md`).

```
Yahoo + StockAnalysis + إفصاح رسمي
  → financial_data (مقارنة واعتماد)      → financial_statements, statement_checks
  → financial / bank / insurance metrics → financial_metrics
  → scoring → signals → turning point → data quality → decision
  → validation → system audit  (قراءة فقط)
  → valuation (عرض) → arabic news → daily report

price_data (جدول مستقل) → price_history
```

| الجانب | الحال |
|---|---|
| اللغة | Python: ‏3.12 في CI، و3.11 في `test_metrics.yml` |
| الاعتماديات | flask، requests، supabase (مدى محدود، بلا ملف قفل) |
| القاعدة | `stocks`، `financial_statements`، `statement_checks`، `financial_metrics`، `price_history`، `company_news` |
| التشغيل | `main.yml` يوميًا 00:13 UTC واحتياطي 03:13، و`price.yml` أيام التداول |
| CI | `tests.yml`: ‏pyflakes وpytest عند push وPR |
| العينة | 21 شركة: 19 تشغيلية، بنك، تأمين |

## المكونات المذكورة في المرجع السابق
**لا يوجد أي منها بهذا الاسم**، لا في الكود ولا في تاريخ git. الأقرب وظيفيًا:

| المكون | الأقرب الحالي | الحالة |
|---|---|---|
| SourceDataLoader | `statement_sources` و`financial_data` | الوظيفة موجودة |
| IntegrationGate | بوابة البيانات في `scoring_engine`، `validation_engine`، `system_audit_engine` | جزئي |
| Trusted Canonical Data | `statement_reconciler` و`statement_checks` | الوظيفة موجودة، والتصحيح على الإنتاج غير مثبت بعد |
| DriverAnalysis | مكونات `score_*` والإشارات | جزئي: لا تحليل محركات صريح |
| DriverComparisonBuilder | لا يوجد | مخطط |
| DriverMateriality | لا يوجد | مخطط |
| FindingEngine | لا يوجد | مخطط |
| InsightLayer | تنبيهات قصيرة في `daily_report` | جزئي |
| AnalysisExecutionLayer | `main.yml` و`daily_report` | الوظيفة موجودة |

لا يُنشأ مكون لمجرد مطابقة الاسم. يُبنى إذا أضاف وظيفة ناقصة.

## التوجه المطلوب مقابل الواقع
| التوجه | الواقع |
|---|---|
| منصة Python معيارية | مكتمل جزئيًا: محركات منفصلة، وبعضها كبير ومتكرر الأدوات |
| تحقق قبل التحليل | مكتمل جزئيًا (B-03) |
| تحليل مالي وتشغيلي | المالي موجود، والتشغيلي (كميات، أسعار، طاقة) غير موجود |
| مقارنة الشركات | ترتيب فقط |
| المادية والاستنتاجات والتفسير | مخطط |
| التقارير | غير مختبر على الإنتاج |
| دعم القرار | مكتمل جزئيًا: درجة مالية دون السعر |
| المحافظ والمخاطر | مخطط |

## المراحل
1. **البيانات:** مكتملة الاستيراد، وتصحيح القديم بانتظار إثبات الإنتاج.
2. **الأساس القديم:** B-03، B-07، B-14، B-12.
3. **الإثبات:** تواريخ الإعلان ثم اختبار تاريخي سليم (B-05)، ثم المعايرة (B-11).
4. **الإكمال:** التفسير والمادية، التنبيهات، المحافظ، الواجهة.

التفاصيل: `README.md`، `.claude/governance/ENGINE_REGISTRY.md`، `.claude/governance/BLOCKERS.md`.
