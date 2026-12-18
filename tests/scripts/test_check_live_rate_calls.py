"""verify.sh check [l]: scripts/check_live_rate_calls.py (reporting-currency.md A8, C11)."""
import importlib.util
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location(
    "check_live_rate_calls", REPO / "scripts" / "check_live_rate_calls.py"
)
chk = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(chk)


def _tree(tmp_path, files, allow=""):
    for rel, text in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    allowlist = tmp_path / "allow.txt"
    allowlist.write_text(allow)
    return allowlist


def test_flags_a_new_call(tmp_path):
    allow = _tree(tmp_path, {"src/services/new.py": "def f():\n    return get_today_usd_cny_rate()\n"})
    problems = chk.run(tmp_path, allow)
    assert problems == ["src/services/new.py:2: live-rate name 'get_today_usd_cny_rate'"]


def test_flags_an_import_and_attribute_call(tmp_path):
    allow = _tree(tmp_path, {
        "src/a.py": "from x import fetch_fx_rates\n",
        "src/b.py": "def f(s):\n    return s.get_latest_rate('USD')\n",
    })
    assert len(chk.run(tmp_path, allow)) == 2


def test_ignores_comments_docstrings_and_variables(tmp_path):
    allow = _tree(tmp_path, {"src/ok.py": (
        '"""Mentions get_today_usd_cny_rate() in a docstring."""\n'
        "# get_today_usd_cny_rate() in a comment\n"
        "today_usd_cny_rate = 7\nprint(today_usd_cny_rate)\n"
    )})
    assert chk.run(tmp_path, allow) == []


def test_permanent_allowlist_paths(tmp_path):
    body = "x = get_latest_rate()\n"
    allow = _tree(tmp_path, {
        "src/services/money/fx.py": body,
        "src/data_manager/currency_converter.py": body,
    })
    assert chk.run(tmp_path, allow) == []


def test_temporary_allowlist_accepts_listed_file(tmp_path):
    allow = _tree(tmp_path, {"src/s.py": "get_today_usd_cny_rate()\n"}, "src/s.py  # WS-5r\n")
    assert chk.run(tmp_path, allow) == []


def test_stale_allowlist_entry_fails(tmp_path):
    allow = _tree(tmp_path, {"src/s.py": "x = 1\n"}, "src/s.py  # WS-5r\n")
    problems = chk.run(tmp_path, allow)
    assert len(problems) == 1 and "stale entry 'src/s.py'" in problems[0]


def test_current_tree_passes_with_seeded_allowlist():
    assert chk.run() == []


def test_ws5r_done_allowlist_empty_and_wrappers_deleted():
    """C10: after WS-5r the temporary allowlist is empty, currency.py is no longer exempt,
    and neither live wrapper exists (src.services.currency, value_trap)."""
    import src.services.currency as currency
    import src.services.value_trap as value_trap

    assert chk.read_allowlist(chk.ALLOWLIST) == []
    assert "src/services/currency.py" not in chk.PERMANENT_FILES
    for module in (currency, value_trap):
        assert not [name for name in chk.FORBIDDEN if hasattr(module, name)]
