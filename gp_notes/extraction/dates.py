"""Report-period detection: which quarter-end a GP letter reports on.

No single signal is always right. A filename often carries the *issue* quarter
("Investor Letter 2026-Q1") while the body reports "as of December 31, 2025";
for a mislabeled file the section headings carry the truth. So the extractors
receive all three signals (`gather_date_evidence`) and choose per section, and
`report_date` (body first, then filename) anchors the default.
"""

from __future__ import annotations

import re
from collections import Counter

_MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
}
_QUARTER_END = {1: "03-31", 2: "03-31", 3: "03-31", 4: "06-30", 5: "06-30", 6: "06-30",
                7: "09-30", 8: "09-30", 9: "09-30", 10: "12-31", 11: "12-31", 12: "12-31"}


def _quarter_end(year: int, month: int) -> str | None:
    return f"{year:04d}-{_QUARTER_END[month]}" if 1 <= month <= 12 else None


def date_from_text(text: str | None) -> str | None:
    """First recognizable date in a short string, snapped to quarter-end (YYYY-MM-DD)."""
    if not text:
        return None
    # YYYY.MM.DD / YYYY-MM-DD / YYYY/MM/DD
    m = re.search(r"(20\d{2})[.\-/](\d{1,2})[.\-/](\d{1,2})", text)
    if m and (qe := _quarter_end(int(m.group(1)), int(m.group(2)))):
        return qe
    # MM.DD.YY
    m = re.search(r"\b(\d{1,2})[.\-/](\d{1,2})[.\-/](\d{2})\b", text)
    if m:
        y2 = int(m.group(3))
        if qe := _quarter_end(2000 + y2 if y2 < 70 else 1900 + y2, int(m.group(1))):
            return qe
    # Q4 2025 / 2025 Q4
    m = re.search(r"\bQ([1-4])[\s\-]?(20\d{2})\b", text, re.IGNORECASE)
    if m:
        q, y = int(m.group(1)), int(m.group(2))
    else:
        m = re.search(r"\b(20\d{2})[\s\-]?Q([1-4])\b", text, re.IGNORECASE)
        if m:
            y, q = int(m.group(1)), int(m.group(2))
    if m:
        return f"{y:04d}-{('03-31', '06-30', '09-30', '12-31')[q - 1]}"
    # "March 31, 2025" / "September 2025"
    m = re.search(
        r"(january|february|march|april|may|june|july|august|september|october|november|december)"
        r"[\s,]+(?:\d{1,2}[\s,]+)?(20\d{2})", text, re.IGNORECASE)
    if m:
        return _quarter_end(int(m.group(2)), _MONTHS[m.group(1).lower()])
    return None


def date_from_body(document_text: str | None) -> str | None:
    """Most frequent quarter-end referenced in the document body.

    Needs a clear winner: at least 3 mentions and 1.5x the runner-up.
    """
    if not document_text:
        return None
    counter: Counter[str] = Counter()
    for m in re.finditer(
            r"\b(january|february|march|april|may|june|july|august|september|october|november|"
            r"december)\s+(\d{1,2}),?\s+(20\d{2})\b", document_text, re.IGNORECASE):
        counter[_quarter_end(int(m.group(3)), _MONTHS[m.group(1).lower()])] += 1
    for m in re.finditer(r"\b(\d{1,2})/(\d{1,2})/(20\d{2})\b", document_text):
        if qe := _quarter_end(int(m.group(3)), int(m.group(1))):
            counter[qe] += 1
    for m in re.finditer(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b", document_text):
        if qe := _quarter_end(int(m.group(1)), int(m.group(2))):
            counter[qe] += 1
    if not counter:
        return None
    top = counter.most_common(2)
    winner, count = top[0]
    if count < 3 or (len(top) == 2 and count < 1.5 * top[1][1]):
        return None
    return winner


def report_date(filename: str, document_text: str | None, source_date: str | None = None) -> str | None:
    """Authoritative report period: body scan, then filename, then the source's own date."""
    return date_from_body(document_text) or date_from_text(filename) or (
        date_from_text(source_date) if source_date else None)


def gather_date_evidence(filename: str, document_text: str | None) -> dict:
    """All date signals, handed to the extractors so they choose per section."""
    from gp_notes.extraction.tables import _split_into_sections

    headings: Counter[str] = Counter()
    if document_text:
        for sec in _split_into_sections(document_text):
            caption = " | ".join(sec.get("caption") or [])
            d = date_from_text(sec.get("title") or "") or (date_from_text(caption) if caption else None)
            if d:
                headings[d] += 1
    return {
        "filename_date": date_from_text(filename),
        "body_scan_date": date_from_body(document_text),
        "dominant_heading_date": headings.most_common(1)[0][0] if headings else None,
        "heading_date_counts": dict(headings),
    }
