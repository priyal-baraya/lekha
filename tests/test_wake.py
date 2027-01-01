"""Checks on keeping the hosted Lekha awake (scripts/wake_app.py, .github/workflows/wake.yml)."""

import importlib.util
import re
from pathlib import Path

import pytest

PROJECT = Path(__file__).parent.parent
WORKFLOW = (PROJECT / ".github" / "workflows" / "wake.yml").read_text(encoding="utf-8")


def load_script():
    spec = importlib.util.spec_from_file_location("wake_app", PROJECT / "scripts" / "wake_app.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_two_missed_runs_in_a_row_still_beat_the_twelve_hour_sleep():
    """Community Cloud sleeps after 12 hours without visitors, and GitHub
    starts scheduled runs late or skips them. Every 8 hours wasn't enough."""
    cron = re.search(r'cron: "([^"]+)"', WORKFLOW).group(1)
    minute, hour, *rest = cron.split()
    assert rest == ["*", "*", "*"]
    every = int(hour.removeprefix("*/"))
    assert hour.startswith("*/") and every * 3 < 12
    assert "workflow_dispatch:" in WORKFLOW              # can also be started by hand


def test_it_can_only_read_the_repository():
    assert re.search(r"permissions:\n  contents: read\n", WORKFLOW)
    assert "secrets." not in WORKFLOW                    # needs no password or token
    assert "timeout-minutes:" in WORKFLOW


def test_it_opens_the_hosted_app_with_the_pinned_playwright():
    """The version is read from requirements-dev.txt, never written twice:
    when it was, Dependabot's Playwright updates failed the tests."""
    pattern = re.search(r"grep -oE '([^']+)' requirements-dev\.txt", WORKFLOW).group(1)
    requirements = (PROJECT / "requirements-dev.txt").read_text(encoding="utf-8")
    assert len(re.findall(pattern, requirements, flags=re.MULTILINE)) == 1      # exactly one version to install
    assert not re.search(r"playwright==\d", WORKFLOW)
    assert "python scripts/wake_app.py https://lekha-bookshops.streamlit.app/" in WORKFLOW


def test_the_script_refuses_a_plain_http_address():
    pytest.importorskip("playwright")
    with pytest.raises(ValueError):
        load_script().wake("http://lekha-bookshops.streamlit.app/")


def test_the_script_needs_one_address():
    pytest.importorskip("playwright")
    assert load_script().main([]) == 2
