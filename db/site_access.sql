-- يُشغّل مرة واحدة من Supabase > SQL Editor، بعد موافقة المالك على نشر الموقع.
-- الموقع يقرأ جدولًا واحدًا جاهزًا (site_snapshots)، ولا يصل إلى جداول التحليل.
-- الدخول: حساب Supabase + صف مفعّل في site_members يضيفه المالك فقط.
-- role يفصل المالك عن العملاء مستقبلًا. لا يوجد عملاء الآن.

CREATE TABLE IF NOT EXISTS public.site_members (
    user_id    uuid        PRIMARY KEY REFERENCES auth.users (id) ON DELETE CASCADE,
    role       text        NOT NULL CHECK (role IN ('owner', 'client')),
    is_active  boolean     NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.site_snapshots (
    snapshot_date date        PRIMARY KEY,
    payload       jsonb       NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE public.site_members   ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.site_snapshots ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON public.site_members, public.site_snapshots
    FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT ON public.site_members, public.site_snapshots TO authenticated;
GRANT SELECT, INSERT, UPDATE ON public.site_snapshots TO service_role;

DROP POLICY IF EXISTS site_members_self ON public.site_members;
CREATE POLICY site_members_self ON public.site_members
    FOR SELECT TO authenticated
    USING (user_id = (SELECT auth.uid()));

-- مقصور على المالك الآن. فتحه للعملاء قرار تجاري منفصل، وبمحتوى يُحدد حينها.
DROP POLICY IF EXISTS site_snapshots_owner ON public.site_snapshots;
CREATE POLICY site_snapshots_owner ON public.site_snapshots
    FOR SELECT TO authenticated
    USING (EXISTS (
        SELECT 1 FROM public.site_members m
        WHERE m.user_id = (SELECT auth.uid()) AND m.is_active AND m.role = 'owner'));

NOTIFY pgrst, 'reload schema';
