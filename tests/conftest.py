"""Shared pytest fixtures. All tests run offline: no Claude, FactSet or database calls."""

import pytest


@pytest.fixture
def failures():
    """Collects failed check labels; the test fails if any were recorded.

    The fundamentals and prompt-caching suites are written as many small
    `_check(cond, label, failures)` calls so that one run reports every
    failing check at once. This fixture turns that list into a pytest verdict.
    """
    found: list = []
    yield found
    assert not found, f"{len(found)} check(s) failed: {found}"


@pytest.fixture(autouse=True)
def _no_api_keys(monkeypatch):
    """Make sure nothing in the test run can reach a paid API."""
    for key in ("ANTHROPIC_API_KEY", "LLAMA_CLOUD_API_KEY", "FACTSET_API_KEY"):
        monkeypatch.delenv(key, raising=False)
