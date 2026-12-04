"""Deterministic unit/scale detection for GP-report tables.

GP tables state their money scale in a header, caption, or section title:
"(Amounts in USD)", "$ in thousands", "(in 000s)", "$mm", "(USD in millions)".
The extraction pipeline strips these captions, so a value printed as "$15.7"
under a "($ in millions)" header must be understood as 15,700,000 — and a value
printed as "1,234" under "(in thousands)" as 1,234,000.

This module is pure string/regex work (no LLM). It exposes:

    detect_multiplier(text)   -> 1 | 1_000 | 1_000_000  (default 1, no marker)

`detect_multiplier` scans for millions markers first (they are the most common
and least ambiguous), then thousands. A stray "$0.6" digit never triggers a
scale on its own — only an explicit textual marker does — so the default of 1
is safe when a table prints no caption.
"""

from __future__ import annotations

import re

# Canonical multipliers we ever emit.
MULT_ONE = 1
MULT_THOUSAND = 1_000
MULT_MILLION = 1_000_000
VALID_MULTIPLIERS = (MULT_ONE, MULT_THOUSAND, MULT_MILLION)

# Millions markers. Matched case-insensitively. Ordered before thousands so an
# ambiguous "$mm" is never mistaken for a thousands marker.
_MILLION_RE = re.compile(
    r"in\s+millions"          # "(USD in millions)", "amounts in millions"
    r"|in\s+mm\b"             # "in mm"
    r"|\$\s*mm\b"             # "$mm", "$ mm"
    r"|\bmillions?\s+of\b"    # "millions of dollars"
    r"|\(\s*000{2}s?\s*\)"    # "(000,000s)" style — rare
    r"|\bin\s+\$?m\b"         # "in $m", "in m"
    r"|\$\s*in\s+m\b",
    re.I,
)

# Thousands markers.
_THOUSAND_RE = re.compile(
    r"in\s+thousands"         # "$ in thousands", "amounts in thousands"
    r"|in\s+000'?s"           # "in 000s", "in 000's"
    r"|\(\s*000'?s?\s*\)"     # "(000s)", "(000's)", "(in 000s)"
    r"|\bthousands?\s+of\b"   # "thousands of dollars"
    r"|\$\s*in\s+000"         # "$ in 000s"
    r"|\bin\s+\$?k\b"         # "in $k", "in k"
    r"|\$\s*000s\b",
    re.I,
)


def detect_multiplier(*texts: "str | None") -> int:
    """Return the money multiplier implied by any of `texts` (title/caption/body).

    Scans each provided text for a millions marker first, then thousands.
    Returns 1_000_000, 1_000, or 1 (the default when no scale marker is found).
    Multiple texts let a caller pass e.g. the section title AND the table
    markdown — the strongest (largest) marker found across all of them wins.
    """
    found = MULT_ONE
    for t in texts:
        if not t:
            continue
        s = str(t)
        if _MILLION_RE.search(s):
            return MULT_MILLION  # millions is the strongest; short-circuit
        if _THOUSAND_RE.search(s):
            found = MULT_THOUSAND
    return found

