import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "check_official", Path(__file__).resolve().parent.parent / "tools" / "check_official.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


def test_cash_is_compared_as_year_to_date_and_never_with_a_missing_quarter():
    log = "\n".join(f"@@VALUE 1150.SR 3M OperatingCashFlow 2026-{m}-30 yahoo=1 second=2 -> {v} yahoo official"
                    for m, v in (("03", -216585000.0), ("06", -2850084000.0), ("09", 8056630000.0)))
    values = tool.stored_values(log)
    assert tool.expected(values, "1150", "OperatingCashFlow", "2026-09") == 4989961000
    del values[("1150", "3M", "OperatingCashFlow", "2026-06")]
    assert tool.expected(values, "1150", "OperatingCashFlow", "2026-09") is None


def test_number_must_sit_next_to_its_label():
    lines = ["Net cash generated from operating activities 4,989,961 537,572", "", "", "Goodwill 777,000"]
    assert tool.is_listed(4989961000, "OperatingCashFlow", lines)
    assert not tool.is_listed(-19552e6, "OperatingCashFlow", lines)
    assert not tool.is_listed(777e6, "OperatingCashFlow", lines)


def test_links_are_read_per_company_and_foreign_hosts_ignored():
    good = "https://data.argaam.com/files/download/a.pdf"
    html = ('<a href="/x/companyid/95">4190 - جرير</a><tr><td><a href="/x/companyid/95"></a></td>'
            f'<td>"{good}" "https://evil.example/b.pdf"</td><td></td></tr>')
    assert tool.pdf_links(html) == {"4190": [[good], []]}
