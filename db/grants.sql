-- يُشغّل مرة واحدة من Supabase > SQL Editor.
--
-- financial_data.py يفشل حاليًا في تحديث stocks.data_status لكل الشركات:
--   42501 permission denied for table stocks
GRANT UPDATE (data_status, updated_at) ON public.stocks TO service_role;
