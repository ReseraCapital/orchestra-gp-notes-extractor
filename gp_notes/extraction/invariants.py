"""Extraction-time invariants: turn SILENT under-extraction into LOUD, flagged,
auto-retried failures.

This repo has a known failure class where an LLM extraction chunk occasionally
returns empty or partial (e.g. an alphabetical band of companies missing from a
Schedule-of-Investments output) with NO error recorded. These helpers are all
deterministic (no LLM) and cheap string ops, used by table extraction
(``extraction/tables.py``) and fundamentals (``extraction/fundamentals.py``):

1. ``count_table_data_rows`` — count candidate data rows in a chunk's markdown
   tables (``|``-lines minus header / separator / total rows). Used to decide
   whether an extracted-row count is suspiciously short → retry the chunk once.

2. ``parse_number`` / ``_numeric_keys_in_text`` / ``_value_appears`` — the
   verbatim-value check: an extracted number is accepted only if it appears
   (after normalizing $/commas/parens/whitespace) in the source text.

All parsing strips ``$``/commas/whitespace and treats parentheses as negative.
"""

from __future__ import annotations

import re


# Rows whose first data cell ends in one of these (case-insensitive) are
# aggregate rows, not candidate data rows — excluded from the row count.
_TOTAL_TOKENS = ("total", "subtotal", "grand total", "sub-total", "sub total")


def _is_separator_row(line: str) -> bool:
    """A markdown table rule line: only ``|``, ``-``, ``:``, spaces (>=1 dash)."""
    s = line.strip()
    return bool(s) and set(s) <= set("|-: ") and "-" in s


def _split_cells(line: str) -> list[str]:
    """Split a markdown table row into trimmed cells."""
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _row_is_total(cells: list[str]) -> bool:
    """True if any cell reads like a Total/Subtotal label (start-of-cell match)."""
    for c in cells:
        cl = c.strip().lower().strip("*_ ")
        if not cl:
            continue
        for tok in _TOTAL_TOKENS:
            if cl == tok or cl.startswith(tok + " ") or cl.startswith(tok + ":"):
                return True
        # also catch a trailing "... total" label ("Portfolio Total")
        if cl.endswith(" total") or cl.endswith(" subtotal"):
            return True
    return False


def count_table_data_rows(markdown: str) -> int:
    """Count candidate data rows across all markdown tables in ``markdown``.

    A "data row" is a line starting with ``|`` that is NOT:
      - a separator / rule line (``|---|---|``),
      - a header row (the row immediately followed by a separator), or
      - a Total / Subtotal aggregate row.

    Prose (non-``|`` lines) is ignored, so a chunk with no tables returns 0 and
    the caller's floor keeps prose chunks from being flagged.
    """
    if not markdown:
        return 0
    lines = markdown.split("\n")
    # Precompute which lines are separators so we can detect header rows.
    is_sep = [_is_separator_row(ln) for ln in lines]
    count = 0
    for i, ln in enumerate(lines):
        s = ln.strip()
        if not s.startswith("|"):
            continue
        if is_sep[i]:
            continue
        # Header row = a table row immediately followed by a separator rule.
        if i + 1 < len(lines) and is_sep[i + 1]:
            continue
        cells = _split_cells(ln)
        if _row_is_total(cells):
            continue
        count += 1
    return count


# ---------------------------------------------------------------------------
# Numeric normalization — one canonical numeric key per value so we can compare
# an extracted value against the source markdown regardless of $/commas/parens/
# scaling notation.
# ---------------------------------------------------------------------------

# A clean single money/number token (optional $, sign, thousands-commas, decimals).
_NUM_TOKEN_RE = re.compile(r"-?\$?\s*\(?-?\$?\d[\d,]*(?:\.\d+)?\)?%?x?")


def parse_number(value) -> float | None:
    """Parse a single numeric token to a float. Deterministic:
      - strips ``$``, commas, ``%``, trailing ``x`` (multiples), whitespace,
      - parentheses => negative (accounting notation),
    Returns None if no clean number is present (e.g. "NA", "S+4.50%" ranges).
    """
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    negative = False
    # Parentheses => negative.
    if s.startswith("(") and s.endswith(")"):
        negative = True
        s = s[1:-1].strip()
    # Leading minus.
    core = s.replace("$", "").replace(",", "").replace("%", "").strip()
    if core.endswith("x") or core.endswith("X"):
        core = core[:-1].strip()
    if core.startswith("-"):
        negative = not negative
        core = core[1:].strip()
    m = re.fullmatch(r"\d+(?:\.\d+)?", core)
    if not m:
        return None
    num = float(core)
    return -num if negative else num


def _numeric_keys_in_text(text: str) -> set[str]:
    """All numeric tokens appearing in ``text``, each normalized to a canonical
    key string (see ``_numeric_key``). Used for the verbatim-value check."""
    keys: set[str] = set()
    if not text:
        return keys
    for m in re.finditer(r"\(?-?\$?\s*\d[\d,]*(?:\.\d+)?\)?", text):
        n = parse_number(m.group(0))
        if n is not None:
            keys.add(_numeric_key(n))
    return keys


def _numeric_key(num: float) -> str:
    """Canonical key for a number so 1234.5 and 1,234.50 and $1,234.5 collide.

    Rounds to 4 decimals then trims trailing zeros; magnitude only is compared
    with sign tolerance by the caller (we store abs)."""
    r = round(abs(num), 4)
    if r == int(r):
        return str(int(r))
    return ("%.4f" % r).rstrip("0").rstrip(".")


# ---------------------------------------------------------------------------
# Totals reconciliation
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Verbatim-value verification
# ---------------------------------------------------------------------------

def _value_appears(num: float, source_keys: set[str]) -> bool:
    """True if ``num`` (or a plausible pre-scaling of it) appears in source_keys.

    The structurer expands a millions/thousands shorthand to full dollars, so a
    full value like 15,700,000 won't literally appear if the source wrote
    "$15.7". Check the value AND its /1e6, /1e3 (and the raw) representations.
    """
    candidates = {num}
    for scale in (1_000_000.0, 1_000.0):
        if abs(num) >= scale and num % scale == 0:
            candidates.add(num / scale)
        # also the non-integer shorthand (15,700,000 / 1e6 = 15.7)
        candidates.add(num / scale)
    for c in candidates:
        if _numeric_key(c) in source_keys:
            return True
    return False
