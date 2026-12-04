"""Defense-in-depth scrubber for the COMMENTARY field.

Commentary should be the GP's narrative prose. Narrating tabular data into
sentences is acceptable, but a RAW markdown table pasted into `commentary` is
not — those belong in `table_data`. The extraction prompt already keeps tables
out of commentary; this scrubber removes any markdown table rows that still leak
through, run once at the end of consolidation. It is intentionally CONSERVATIVE:
it only strips lines that are markdown table rows (or their separator lines) and
leaves all prose — including data described in sentences — untouched.
"""
from __future__ import annotations

import re

# A markdown table row is a line that starts (after optional whitespace) with a
# pipe. Prose virtually never starts a line with "|", so this is safe.
_TABLE_ROW = re.compile(r"^\s*\|.*$", re.M)


def scrub_commentary(text):
    """Return `text` with any markdown table rows removed; prose is preserved.

    Non-string / empty inputs pass through unchanged. Commentary with no pipe
    characters is returned as-is (fast path).
    """
    if not isinstance(text, str) or not text.strip() or "|" not in text:
        return text
    cleaned = _TABLE_ROW.sub("", text)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()
