"""يشغّل محرك الأخبار العربية حيًا بقاعدة مؤقتة في الذاكرة (لا كتابة في الإنتاج)."""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
os.environ.update(SUPABASE_URL="http://memory", SUPABASE_SECRET_KEY="memory")

import supabase  # noqa: E402
from fakes import FakeSupabase, stock  # noqa: E402

db = FakeSupabase()
supabase.create_client = lambda *_: db

import arabic_news  # noqa: E402

db.tables["stocks"] = [stock(i, s) for i, s in enumerate(arabic_news.COMPANIES, 1)]
arabic_news.run_arabic_news()
print("saved rows (memory):", len(db.tables.get("company_news", [])))
