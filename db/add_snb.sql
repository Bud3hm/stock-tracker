-- يُشغّل مرة واحدة من Supabase > SQL Editor: إضافة البنك الأهلي السعودي.
INSERT INTO public.stocks (symbol, company_name, sector, analysis_model, priority, is_active)
SELECT '1180.SR', 'البنك الأهلي السعودي', sector, 'bank', priority, true
FROM public.stocks
WHERE symbol = '1150.SR'
  AND NOT EXISTS (SELECT 1 FROM public.stocks WHERE symbol = '1180.SR');
