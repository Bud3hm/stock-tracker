-- يُشغّل مرة واحدة من Supabase > SQL Editor.
-- سجل الاختبار الفعلي: درجة كل شركة وسعرها يوم صدورها.
-- إضافة فقط: لا UPDATE ولا DELETE، حتى لا تتغير النتيجة بعد معرفة السعر.
CREATE TABLE IF NOT EXISTS public.score_snapshots (
    stock_id        bigint      NOT NULL REFERENCES public.stocks (id),
    snapshot_date   date        NOT NULL,
    period_end      date        NOT NULL,
    decision_score  numeric     NOT NULL,
    price           numeric     NOT NULL,
    shares_estimate numeric,
    code_version    text,
    created_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (stock_id, snapshot_date)
);

ALTER TABLE public.score_snapshots ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.score_snapshots FROM anon, authenticated, service_role;
GRANT SELECT, INSERT ON public.score_snapshots TO service_role;

NOTIFY pgrst, 'reload schema';
