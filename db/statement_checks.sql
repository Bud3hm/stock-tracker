-- يُشغّل مرة واحدة من Supabase > SQL Editor.
-- سجل مقارنة المصادر: قيمة كل مصدر، والرقم المعتمد، وسبب اعتماده.
CREATE TABLE IF NOT EXISTS public.statement_checks (
    stock_id            bigint      NOT NULL REFERENCES public.stocks (id),
    item                text        NOT NULL,
    period_end          date        NOT NULL,
    period_type         text        NOT NULL,
    value               numeric,
    source              text        NOT NULL,
    status              text        NOT NULL,
    yahoo_value         numeric,
    stockanalysis_value numeric,
    official_value      numeric,
    derived             boolean     NOT NULL DEFAULT false,
    checked_at          timestamptz NOT NULL,
    PRIMARY KEY (stock_id, item, period_end, period_type)
);

ALTER TABLE public.statement_checks ENABLE ROW LEVEL SECURITY;
GRANT SELECT, INSERT, UPDATE ON public.statement_checks TO service_role;
