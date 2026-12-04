"""Fast, no-network unit tests for the prompt-caching split.

CRITICAL INVARIANT: the prompt text the model sees must be byte-identical to
before caching was added. These tests re-render the STATIC + TAIL halves and
assert their concatenation equals the original single-template render, plus
verify the shape of the cached content blocks.

Usage:
    pytest tests/test_prompt_caching.py
"""

import sys

# Make repo root importable when run from anywhere.

from gp_notes.extraction.commentary import (  # noqa: E402
    EXTRACTION_PROMPT,
    EXTRACTION_PROMPT_STATIC,
    EXTRACTION_PROMPT_TAIL,
)
from gp_notes.extraction.tables import (  # noqa: E402
    TABLE_EXTRACTION_PROMPT,
    TABLE_EXTRACTION_PROMPT_STATIC,
    TABLE_EXTRACTION_PROMPT_TAIL,
)
from gp_notes.llm.utils import cached_content_blocks  # noqa: E402


# Dummy render values. Deliberately include braces-free multi-line text and a
# few tricky characters to make sure .format() on each half behaves like the
# whole-template .format().
_MANAGER = "## Manager Context\nThis PDF is from \"Acme Capital\".\n\n"
_REPORT_DATE = "## Report Period\nPeriod ending **2025-12-31**.\n\n"
_HOLDINGS = "- Company A\n- Company B, Inc.\n- Company C"
_CHUNK = "Page 1 text\n| Company | Value |\n|---|---|\n| A | $5 |\nmore text 100%"
_CHUNK_CTX = "## This Chunk\nSection: Schedule of Investments\n\n"


def _check(cond: bool, label: str, failures: list):
    marker = "PASS" if cond else "FAIL"
    print(f"  [{marker}] {label}")
    if not cond:
        failures.append(label)


def test_extraction_prompt_byte_identical(failures):
    print("\nEXTRACTION_PROMPT split re-render is byte-identical:")
    original = EXTRACTION_PROMPT.format(
        manager_context=_MANAGER,
        report_date_context=_REPORT_DATE,
        known_holdings=_HOLDINGS,
        document_text=_CHUNK,
    )
    static = EXTRACTION_PROMPT_STATIC.format(
        manager_context=_MANAGER,
        report_date_context=_REPORT_DATE,
        known_holdings=_HOLDINGS,
    )
    tail = EXTRACTION_PROMPT_TAIL.format(document_text=_CHUNK)
    _check(static + tail == original, "STATIC + TAIL == original render", failures)
    # Empty-context render (standalone/CLI callers pass "").
    original_empty = EXTRACTION_PROMPT.format(
        manager_context="", report_date_context="",
        known_holdings=_HOLDINGS, document_text=_CHUNK,
    )
    static_empty = EXTRACTION_PROMPT_STATIC.format(
        manager_context="", report_date_context="", known_holdings=_HOLDINGS,
    )
    tail_empty = EXTRACTION_PROMPT_TAIL.format(document_text=_CHUNK)
    _check(static_empty + tail_empty == original_empty,
           "STATIC + TAIL == original render (empty context)", failures)


def test_table_prompt_byte_identical(failures):
    print("\nTABLE_EXTRACTION_PROMPT split re-render is byte-identical:")
    original = TABLE_EXTRACTION_PROMPT.format(
        manager_context=_MANAGER,
        report_date_context=_REPORT_DATE,
        known_holdings=_HOLDINGS,
        chunk_context=_CHUNK_CTX,
        document_text=_CHUNK,
    )
    static = TABLE_EXTRACTION_PROMPT_STATIC.format(
        manager_context=_MANAGER,
        report_date_context=_REPORT_DATE,
        known_holdings=_HOLDINGS,
    )
    tail = TABLE_EXTRACTION_PROMPT_TAIL.format(
        chunk_context=_CHUNK_CTX, document_text=_CHUNK,
    )
    _check(static + tail == original, "STATIC + TAIL == original render", failures)
    # Empty chunk_context (legacy page-grouped chunker passes "").
    original_empty = TABLE_EXTRACTION_PROMPT.format(
        manager_context=_MANAGER, report_date_context=_REPORT_DATE,
        known_holdings=_HOLDINGS, chunk_context="", document_text=_CHUNK,
    )
    tail_empty = TABLE_EXTRACTION_PROMPT_TAIL.format(
        chunk_context="", document_text=_CHUNK,
    )
    _check(static + tail_empty == original_empty,
           "STATIC + TAIL == original render (empty chunk_context)", failures)


def test_cached_content_blocks(failures):
    print("\ncached_content_blocks shape:")
    blocks = cached_content_blocks("STATIC_PREFIX", "VARYING_TAIL")
    _check(len(blocks) == 2, "two blocks when static is non-empty", failures)
    _check(blocks[0]["type"] == "text" and blocks[0]["text"] == "STATIC_PREFIX",
           "first block carries the static text", failures)
    _check(blocks[0].get("cache_control") == {"type": "ephemeral", "ttl": "1h"},
           "first block has cache_control ephemeral ttl 1h", failures)
    _check("cache_control" not in blocks[1],
           "second block has NO cache_control", failures)
    _check(blocks[1]["text"] == "VARYING_TAIL",
           "second block carries the varying text", failures)
    _check(blocks[0]["text"] + blocks[1]["text"] == "STATIC_PREFIXVARYING_TAIL",
           "block texts concatenate to the full prompt", failures)

    print("\ncached_content_blocks with empty static:")
    single = cached_content_blocks("", "ONLY_TAIL")
    _check(len(single) == 1, "single block when static is empty", failures)
    _check(single[0]["text"] == "ONLY_TAIL" and "cache_control" not in single[0],
           "single block is the varying text, no cache_control", failures)


def main():
    failures: list = []
    print("#" * 70)
    print("# Prompt-caching split tests (no network)")
    print("#" * 70)
    test_extraction_prompt_byte_identical(failures)
    test_table_prompt_byte_identical(failures)
    test_cached_content_blocks(failures)

    print("\n" + "=" * 70)
    if failures:
        print(f"FAILED: {len(failures)} check(s) failed: {failures}")
        sys.exit(1)
    print("ALL CHECKS PASSED")


if __name__ == "__main__":
    main()
