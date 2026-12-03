"""Shared pytest setup: the scripts folder on sys.path and one session-wide fixture project (file mode)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent
SCRIPTS = TESTS.parent
for folder in (SCRIPTS, TESTS):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import fixture_project  # noqa: E402  (needs the path above)


@pytest.fixture(scope="session")
def project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A fresh copy of the synthetic UAE pharmacy project (config, rules, exports, Search Console file)."""
    return fixture_project.write_project(tmp_path_factory.mktemp("pharmacy"), fixture_project.RULES_SOURCE)
