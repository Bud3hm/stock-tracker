"""حدود الإنتاج: من يحمل مفتاح القاعدة، وتحت أي شروط."""

import re
from pathlib import Path

import pytest

FOLDER = Path(__file__).resolve().parent.parent / ".github/workflows"
FILES = {p.name: p.read_text(encoding="utf-8") for p in FOLDER.glob("*.yml")}
WRITERS = {"main.yml", "price.yml"}
READERS = {"system_audit_test.yml", "test_validation.yml", "test_backtest.yml",
           "signal_validation_audit.yml", "test_source_benchmark.yml",
           "test_source_reconciliation.yml", "test_news_data.yml"}
SECRET = {name for name, text in FILES.items() if "secrets." in text}


def test_only_known_workflows_hold_the_production_key():
    assert SECRET == WRITERS | READERS


@pytest.mark.parametrize("name", sorted(WRITERS | READERS))
def test_production_key_needs_main_and_a_time_limit(name):
    text = FILES[name]
    assert "if: github.ref == 'refs/heads/main'" in text and "timeout-minutes:" in text
    assert re.search(r"(?m)^permissions:\n  contents: read\n\n", text)
    assert not re.search(r"(?m)^  (push|pull_request|pull_request_target):", text)


@pytest.mark.parametrize("name", sorted(WRITERS))
def test_two_writers_of_one_pipeline_never_overlap(name):
    assert "concurrency:" in FILES[name] and "cancel-in-progress: false" in FILES[name]


@pytest.mark.parametrize("name", sorted(READERS))
def test_readers_run_code_that_cannot_write(name):
    script = re.search(r"run: python (\w+\.py)", FILES[name])[1]
    code = (FOLDER.parent.parent / script).read_text(encoding="utf-8")
    if name == "test_news_data.yml":
        assert 'NEWS_TEST_MODE: "true"' in FILES[name]
    else:
        assert not re.search(r"(?m)^\s*\.(upsert|insert|delete|update)\(|\)\.(upsert|insert|delete)\(", code)


def test_optional_stages_cannot_fail_silently():
    text = FILES["main.yml"]
    steps = [s for s in text.split("      - name: ") if "continue-on-error: true" in s]
    assert steps and all(re.search(r"(?m)^        id: \w+$", s) for s in steps)
    assert "contains(steps.*.outcome, 'failure')" in text
    order = [text.index(f"python {n}.py") for n in (
        "outlook", "advisor", "decision_ledger", "forward_test", "daily_report", "site_publish")]
    assert order == sorted(order)


def test_daily_schedule_has_a_backup_that_skips_a_finished_day():
    text = FILES["main.yml"]
    crons = re.findall(r'(?m)^    - cron: "(\d+) (\d+) \* \* \*"', text)
    # كلها بعد منتصف الليل UTC: تاريخ التشغيل واحد في UTC والرياض
    assert len(crons) == 2 and all(int(hour) < 6 for _, hour in crons)
    assert "needs.check.outputs.needed == 'true'" in text
    assert "|| done=0" in text and "secrets." not in text.split("financial-pipeline:\n\n    needs")[0]
