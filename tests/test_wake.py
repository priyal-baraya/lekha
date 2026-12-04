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


def test_it_runs_well_inside_the_twelve_hour_sleep():
    """Community Cloud sleeps after 12 hours without visitors."""
    cron = re.search(r'cron: "([^"]+)"', WORKFLOW).group(1)
    minute, hour, *rest = cron.split()
    assert rest == ["*", "*", "*"]
    every = int(hour.removeprefix("*/"))
    assert hour.startswith("*/") and every <= 11
    assert "workflow_dispatch:" in WORKFLOW              # can also be started by hand


def test_it_can_only_read_the_repository():
    assert re.search(r"permissions:\n  contents: read\n", WORKFLOW)
    assert "secrets." not in WORKFLOW                    # needs no password or token
    assert "timeout-minutes:" in WORKFLOW


def test_it_opens_the_hosted_app_with_the_pinned_playwright():
    requirement = next(line for line in (PROJECT / "requirements-dev.txt").read_text(encoding="utf-8").splitlines()
                       if line.startswith("playwright=="))
    assert requirement.split()[0] in WORKFLOW            # same version as the screenshots use
    assert "python scripts/wake_app.py https://lekha-bookshops.streamlit.app/" in WORKFLOW


def test_the_script_refuses_a_plain_http_address():
    pytest.importorskip("playwright")
    with pytest.raises(ValueError):
        load_script().wake("http://lekha-bookshops.streamlit.app/")


def test_the_script_needs_one_address():
    pytest.importorskip("playwright")
    assert load_script().main([]) == 2
