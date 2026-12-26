-- يُشغّل مرة واحدة من Supabase > SQL Editor. لا يحذف ولا يغير أي جدول موجود.
--
-- سجل القرارات: كل قرار مع كل رقم بُني عليه ورقم نسخة الكود، في كل تشغيل.
-- إضافة فقط: التعديل والحذف مرفوضان حتى من SQL Editor، والوقت من الخادم لا من البرنامج.

-- المدخلات الكبيرة تُحفظ مرة واحدة ببصمتها، وتتكرر الإشارة إليها ما دامت لم تتغير.
CREATE TABLE IF NOT EXISTS public.decision_inputs (
    hash        text        PRIMARY KEY,
    kind        text        NOT NULL CHECK (kind IN ('statements', 'checks', 'metrics')),
    content     text        NOT NULL,
    recorded_at timestamptz NOT NULL DEFAULT now(),
    CHECK (hash = encode(sha256(convert_to(content, 'UTF8')), 'hex'))
);

CREATE TABLE IF NOT EXISTS public.decision_ledger (
    run_id          text        NOT NULL,
    stock_id        bigint      NOT NULL REFERENCES public.stocks (id),
    decision_date   date        NOT NULL,
    code_version    text        NOT NULL,
    record          jsonb       NOT NULL,
    statements_hash text        NOT NULL REFERENCES public.decision_inputs (hash),
    checks_hash     text        NOT NULL REFERENCES public.decision_inputs (hash),
    metrics_hash    text        NOT NULL REFERENCES public.decision_inputs (hash),
    recorded_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, stock_id)
);

CREATE INDEX IF NOT EXISTS decision_ledger_date ON public.decision_ledger (decision_date);

ALTER TABLE public.decision_inputs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.decision_ledger ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON public.decision_inputs, public.decision_ledger
    FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT ON public.decision_inputs, public.decision_ledger TO service_role;
-- recorded_at مستبعد عمدًا: لا يستطيع البرنامج كتابة وقت غير حقيقي
GRANT INSERT (hash, kind, content) ON public.decision_inputs TO service_role;
GRANT INSERT (run_id, stock_id, decision_date, code_version, record,
              statements_hash, checks_hash, metrics_hash)
    ON public.decision_ledger TO service_role;

CREATE OR REPLACE FUNCTION public.reject_history_change() RETURNS trigger
LANGUAGE plpgsql SET search_path = '' AS $$
BEGIN
    RAISE EXCEPTION '% مرفوض: % سجل تاريخي للإضافة فقط', TG_OP, TG_TABLE_NAME;
END $$;
REVOKE ALL ON FUNCTION public.reject_history_change() FROM PUBLIC, anon, authenticated;

CREATE OR REPLACE TRIGGER append_only BEFORE UPDATE OR DELETE OR TRUNCATE
    ON public.decision_inputs FOR EACH STATEMENT EXECUTE FUNCTION public.reject_history_change();
CREATE OR REPLACE TRIGGER append_only BEFORE UPDATE OR DELETE OR TRUNCATE
    ON public.decision_ledger FOR EACH STATEMENT EXECUTE FUNCTION public.reject_history_change();
CREATE OR REPLACE TRIGGER append_only BEFORE UPDATE OR DELETE OR TRUNCATE
    ON public.score_snapshots FOR EACH STATEMENT EXECUTE FUNCTION public.reject_history_change();

NOTIFY pgrst, 'reload schema';
