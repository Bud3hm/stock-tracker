import importlib
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

os.environ.update(
    SUPABASE_URL="http://fake", SUPABASE_SECRET_KEY="fake", SUPABASE_KEY="fake"
)

ENGINES = [p.stem for p in ROOT.glob("*.py")]


@pytest.fixture
def load(monkeypatch):
    """load(db, yahoo) -> دالة تستورد أي محرك مربوطًا بالقاعدة الوهمية."""
    import requests
    import supabase
    import time

    def bind(db, yahoo=None):
        monkeypatch.setattr(supabase, "create_client", lambda *_: db)
        monkeypatch.setattr(time, "sleep", lambda _: None)
        if yahoo:
            monkeypatch.setattr(requests, "get", yahoo.get)
        for name in ENGINES:
            sys.modules.pop(name, None)
        # الشركات هنا وهمية وإن حملت رمزًا حقيقيًا: لا تختلط بالإفصاحات الفعلية
        sources = importlib.import_module("statement_sources")
        monkeypatch.setattr(sources, "load_official", lambda symbol: {})
        trust = importlib.import_module("confidence")
        monkeypatch.setattr(trust, "third_values", lambda symbol: {})
        return importlib.import_module

    return bind
