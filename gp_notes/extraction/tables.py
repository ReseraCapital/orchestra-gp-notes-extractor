"""Claude API extraction of TABLE DATA from parsed PDF text.

Separate flow from the commentary extractor — uses larger chunks to preserve
table integrity, and a prompt focused purely on structured/tabular data.
"""

import json
import os
import re
import time
from typing import Callable, Optional

import anthropic

from gp_notes.llm.batch import resubmit_chunks, submit_and_poll
from gp_notes.llm.utils import thinking_kwargs
from gp_notes.config import CLAUDE_MODEL
from gp_notes.extraction.invariants import count_table_data_rows
from gp_notes.llm.utils import (
    cached_content_blocks,
    prewarm_prompt_cache,
    response_text,
)

# Row-count guard thresholds. A chunk whose extracted row count falls below
# SHORT_RATIO of the candidate data rows counted in its source markdown is
# "suspect" (likely a silent partial/empty result) and gets re-run once. The
# floor keeps small / prose-y chunks from being flagged — a chunk with fewer
# than MIN_ROWS_TO_GUARD candidate rows is never checked.
GUARD_SHORT_RATIO = 0.60
GUARD_MIN_ROWS = 5


# Long alphabetical schedules (e.g. a 280-line direct-lending Schedule of
# Investments) were silently under-extracted: the prompt asks Claude to
# re-emit every company's table verbatim, and a 150k-char chunk's output
# overflowed the old 16,384 output-token cap. Claude stopped mid-stream and
# the salvage parser dropped the truncated tail — losing the back half of the
# alphabet. Smaller input chunks + a larger output budget keep each chunk's
# full output inside the cap. (Truncation is now also surfaced loudly in
# batch_utils via the max_tokens stop_reason check.)
#
# Even at 60k chars / 32k output, the densest ASDLF II schedule chunks still
# truncated (chunk hit max_tokens, dropped a trailing alphabetical band). The
# Schedule re-emits full-width rows, so the output/input token ratio is high —
# a 60k-char chunk can need >32k output tokens. Shrinking the input chunk and
# raising the output cap to Sonnet's 64k max gives ~3x headroom per chunk.
MAX_TABLE_CHUNK_CHARS = 40_000  # ~10k tokens in; was 60_000 (then 150_000)
TABLE_MAX_OUTPUT_TOKENS = 64_000  # Sonnet 4.x max output; was 32_000 (then 16_384)


def get_client() -> anthropic.Anthropic:
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        raise ValueError("ANTHROPIC_API_KEY environment variable not set")
    return anthropic.Anthropic(api_key=api_key, timeout=120.0, max_retries=2)


TABLE_EXTRACTION_PROMPT = """\
You are an expert analyst extracting TABULAR / STRUCTURED DATA about portfolio companies
from a private equity GP (General Partner) investor report.

## Your Goal

Extract ALL tables, schedules, and structured numerical data that relate to a SPECIFIC
portfolio company. This includes:

- **Portfolio Summary Tables**: Company name, cost basis, fair value, % of fund, MOIC, IRR
- **Schedule of Investments**: Detailed holdings tables with investment dates, amounts, valuations
- **Portfolio Company Financials**: Revenue, EBITDA, margins, growth rates in tabular form
- **Realization / Exit Tables**: Proceeds, distributions, DPI tables by company
- **Capital Account Details**: Per-company capital deployed, distributions, remaining value
- **Valuation Summaries**: Write-ups/write-downs by company, NAV bridge tables
- **Deal Activity Tables**: New investments, follow-ons, add-ons with amounts and dates

{manager_context}{report_date_context}## Reference Holdings (recognition aid ONLY — NOT a filter)

The names below are holdings already in our database. Use them ONLY to recognize and
normalize company names you encounter (e.g. tying "Accertify" to "Accertify, Inc."). This
list is INCOMPLETE and is provided purely as a spelling/recognition aid.

CRITICAL — do NOT use this list to decide what to extract. You MUST extract EVERY company
that appears in any table, **including companies that are NOT in this list**. A company
being absent from the list is never a reason to skip it or abbreviate its data. Treat a
dense multi-company "Schedule of Investments" the same way: emit a separate entry for
EVERY company row, not just the ones you recognize.

{known_holdings}

## Instructions

1. **Find EVERY table or structured data section** that contains company-level data.
   Look in ALL sections — not just "Portfolio Summary". Tables appear throughout:
   financial statements, capital accounts, appendices, deal sheets, etc.
   Extract every company you see — never skip one because it is unfamiliar or missing
   from the Reference Holdings list above.

2. **For each company found in a table**, extract the COMPLETE table data preserving
   its structure. Include ALL columns, rows, headers, and footnotes related to that company.

   COLUMN FIDELITY (critical — do NOT misalign data):
   - Reproduce EVERY column header verbatim and in the SAME ORDER as the source.
     Never drop, merge, rename, reorder, or abbreviate a column — even empty ones.
   - The header row and each data row MUST have the SAME number of cells. If a
     cell is blank in the source, emit an empty cell (`||`) — do not omit it.
     A header with fewer columns than its data row is a BUG; never produce one.
   - Asset-Level Returns tables are wide and easy to mangle. Keep ALL of these
     columns when present, in order: Investment Name, Closing Date, (Exit Date),
     Hold Period, Current Commitment, Invested Capital, Realized Proceeds,
     Unrealized Value, Total Value, Gross IRR, Gross MOIC, Fair Value % of Par.
     The "Realized Investments" sub-table legitimately has NO Unrealized Value
     column (the deal is fully exited) — keep it that way; do not invent one and
     do not slide Total Value into an Unrealized position.

3. **Preserve table formatting** as closely as possible:
   - Use markdown table format (|col1|col2|...) when the data is clearly tabular
   - Use key-value format (Field: Value) for simpler structured data
   - Include column headers and any footnote markers

4. **CRITICAL — Convert scaled numbers to their FULL actual values**:
   Tables often display numbers in shortened form with a note like
   "In Millions", "In Thousands", "$000s", "($ in millions)", "($M)", "(in 000s)", etc.
   This note may appear in the table header, title, subtitle, column header, or footnote.
   When you detect this:
   - Multiply every monetary/numeric value by the appropriate factor
   - "$1.5" in a table labeled "In Millions" → "$1,500,000"
   - "2,340" in a table labeled "In Thousands" → "2,340,000"
   - Percentages, multiples (e.g., 2.3x), and ratios should NOT be scaled
   - Remove the "In Millions" / "In Thousands" label from the output since the
     numbers are now full values

4. **If a table spans multiple companies**, extract the relevant row(s) for each company
   separately, but INCLUDE the column headers with each extraction so the data is
   self-contained.

5. **Combine all table data for the same company** in the same section into one entry.
   If the same company appears in multiple tables in this chunk, create separate entries
   (one per table/section).

6. **Determine the valuation date**: Look for quarter-end dates in section headers,
   report titles, or "as of" dates. Use YYYY-MM-DD quarter-end format.

7. **Identify the fund**: Which fund does this table belong to? Look for fund names
   in section headers, table headers, or context.

8. **Give every table a short, descriptive title** in `section_title`. The title
   should describe WHAT the table contains — not just the document section it
   came from. Examples of good titles:
     - "Investment Summary"
     - "Purchase Metrics"
     - "Quarterly Performance" or "Performance vs. Prior Year"
     - "Realizations / Exits"
     - "Schedule of Investments"
     - "Capital Account"
     - "Valuation Bridge"
     - "Add-on Acquisitions"
   If the same company has 3 different tables in this chunk (e.g.
   "Purchase Metrics", "Quarterly Performance", "Realizations"), each entry
   should have its own distinct title — DO NOT reuse the same title across
   tables. The title is rendered as the heading above the table in the UI,
   so make it readable and specific.

9. **Classify holding_status from table evidence only.** Tables don't carry
   narrative, so be conservative: only commit to a non-"unknown" value when
   the table itself contains direct evidence.

   - "fully_realized" — ONLY if BOTH conditions hold:
     - Table column shows "Realized Value" / "Realized Proceeds" > 0 AND
       "Unrealized Value" / "Remaining Fair Value" / "Remaining Cost" = 0
     - OR the table appears under an explicit heading like "Fully Realized
       Investments" / "Realized Investments" (the row's own heading, not a
       broader "Realizations" section that mixes full + partial)

   - "current" — ONLY if:
     - Table shows "Unrealized Value" / "Fair Value (remaining)" > 0 (regardless
       of whether realized columns are also > 0 — partial realizations stay current)
     - OR the table appears under an explicit "Active Investments" / "Current
       Portfolio" / "Unrealized Investments" heading

   - "unknown" — DEFAULT for everything else, including:
     - Schedule of Investments rows with only Cost / Fair Value columns
     - Capital Account schedules
     - Performance tables (revenue, EBITDA, margins) with no realization columns
     - Tables under "Investment Activity" / "Portfolio Update" mixed sections
     - Any table where the column structure doesn't directly answer the question

   Do NOT infer status from MOIC/IRR values, dates, or footnote text without an
   explicit "still held" / "fully exited" claim. When in doubt, "unknown".

## Completeness Requirements (CRITICAL — do not skip)

1. Extract EVERY table and EVERY company row visible in this chunk — never stop
   early on a long schedule. A Schedule of Investments listing 20 companies must
   yield 20 entries.
2. If ONE company has MULTIPLE distinct tables in this chunk (e.g. Investment
   Summary, Financial/Quarterly Performance, Debt Detail, Returns History), emit
   a SEPARATE entry per table — each with its own descriptive `section_title` and
   its own self-contained `table_data`. NEVER concatenate different tables into a
   single `table_data` block.
3. Reproduce EVERY column and EVERY row of each table; never truncate a table.

4. This chunk almost always contains tables. Return [] ONLY for purely
   non-tabular text. If ANY company appears in ANY table here, extract it.
   When a chunk holds many companies (a long Schedule of Investments or a
   multi-company performance grid), extract EVERY one — do not stop after
   the first several rows.

## Output Format

Return a JSON array. Each element:
- "holding_name_extracted": company name exactly as it appears in the table
- "fund_name_extracted": fund name if identifiable, or null
- "table_data": the COMPLETE structured data for this company, preserving formatting.
  Header cells and data cells MUST align 1:1 (same column count); never drop a
  header column (see "COLUMN FIDELITY" above)
- "valuation_date_extracted": valuation date in YYYY-MM-DD format (quarter-end)
- "confidence": your confidence in the extraction (0.0 to 1.0)
- "section_title": SHORT descriptive title for this table (per the rules above) —
  becomes the on-screen heading above the rendered table
- "holding_status": one of "current" | "fully_realized" | "unknown" — apply rule 9
- "holding_status_reason": one short sentence (≤ 200 chars) citing the specific
  table column / heading that drove the classification. For "unknown", say which
  signal was missing (e.g. "Schedule of Investments row; no realization columns").

Return ONLY the JSON array. No explanation, no preamble.
If no table data for any holdings is found in this section, return exactly: []

{chunk_context}Document text:
{document_text}
"""


# Prompt-caching split. Placeholder order in the template is:
#   manager_context, report_date_context, known_holdings  (all STATIC — identical
#   for every chunk in a batch), then chunk_context, document_text (both VARYING
#   per chunk). We split at the FIRST varying placeholder ({chunk_context}), so
#   the cacheable static prefix is everything before it. Splitting the existing
#   template guarantees STATIC + TAIL is byte-identical to the original prompt.
_TABLE_SPLIT = TABLE_EXTRACTION_PROMPT.split("{chunk_context}")
assert len(_TABLE_SPLIT) == 2, (
    "TABLE_EXTRACTION_PROMPT must contain exactly one {chunk_context} placeholder"
)
TABLE_EXTRACTION_PROMPT_STATIC = _TABLE_SPLIT[0]
TABLE_EXTRACTION_PROMPT_TAIL = "{chunk_context}" + _TABLE_SPLIT[1]


def _build_manager_context(manager: str | None, known_funds: list[str] | None) -> str:
    if not manager:
        return ""
    funds_block = ""
    if known_funds:
        funds_str = "\n".join(f"- {f}" for f in known_funds)
        funds_block = (
            f"\nKnown {manager} funds (use these exact names in `fund_name_extracted` "
            f"when a table belongs to one):\n{funds_str}\n"
        )
    return (
        f"## Manager Context\n"
        f"This PDF is from a SINGLE manager: \"{manager}\". Every table in this\n"
        f"document belongs to a {manager} fund. If a table header uses just\n"
        f"\"Fund V\" or similar, treat it as a {manager} fund.\n"
        f"{funds_block}\n"
    )


def _build_report_date_context(report_date: str | None) -> str:
    if not report_date:
        return ""
    return (
        f"## Report Period\n"
        f"This PDF reports on the period ending **{report_date}**. Use\n"
        f"{report_date} as `valuation_date_extracted` for EVERY table.\n"
        f"If a table shows side-by-side prior-year columns (e.g.\n"
        f"\"YTD 3/31/2024\" alongside \"YTD 3/31/2025\"), the table itself\n"
        f"still belongs to {report_date} — emit {report_date}, NOT the\n"
        f"prior-year column header.\n\n"
    )


def _build_date_evidence_context(ev: dict | None) -> str:
    """Multi-signal reporting-period block: surface ALL date signals and let
    the model pick the period each table actually reports on.

    Used instead of the single-anchor `_build_report_date_context` whenever
    the pipeline supplies `date_evidence`. No single
    signal is reliable on its own — a mislabeled filename ("2023.03.31" on a
    Q1-2024 report) is corrected by the section headings, while an "Investor
    Letter 2026-Q1" whose body reports December 31 2025 is corrected by the
    body scan — so we present filename / dominant-heading / body-scan dates
    and defer to the content.
    """
    if not ev:
        return ""
    head = ev.get("dominant_heading_date")
    body = ev.get("body_scan_date")
    fn = ev.get("filename_date")
    if not (head or body or fn):
        return ""
    lines = []
    if head:
        lines.append(f"- Most common period across this document's section headings: **{head}**")
    if body:
        lines.append(f"- Most frequent quarter-end date in the document body: **{body}**")
    if fn:
        lines.append(
            f"- Filename suggests: {fn}  (LOW reliability — filenames often encode the "
            f"date the report was *issued/sent*, not the period it covers)"
        )
    signals = "\n".join(lines)
    return (
        "## Reporting Period — infer from the DOCUMENT CONTENT\n"
        "Set `valuation_date_extracted` to the quarter-end (YYYY-MM-DD) of the period "
        "each table actually reports on. The document content is authoritative; the "
        "signals below are only hints to disambiguate when a date is implicit:\n"
        f"{signals}\n"
        "Rules:\n"
        "- Prefer a table/section's own \"as of …\" / \"Q_ 20__\" / \"period ended …\" "
        "heading over the filename when they disagree.\n"
        "- If a table shows prior-year comparison columns (e.g. \"3/31/2024\" beside "
        "\"3/31/2025\"), emit the CURRENT reporting period, NOT the prior-year column.\n"
        "- Do NOT use \"subsequent to quarter-end\" event dates as the valuation date.\n\n"
    )


def extract_all_tables(
    document_text: str,
    all_known_holdings: list[str],
    all_valuation_dates: list[str] | None = None,  # kept for back-compat; no longer used
    progress_callback: Optional[Callable] = None,
    manager: str | None = None,
    known_funds: list[str] | None = None,
    report_date: str | None = None,
    date_evidence: dict | None = None,
    model: str | None = None,
) -> tuple[list[dict], int, dict]:
    """Extract table data for ALL holdings in a single pass.

    `model` (None -> CLAUDE_MODEL) picks the extraction model per-run.

    Uses larger chunks than the commentary extractor to preserve table integrity.

    `manager` and `known_funds` are optional context — when provided, they
    inject a Manager Context block into the prompt so tables labelled only
    with a generic fund name ("Fund V") get fully qualified.

    Note: `all_valuation_dates` is accepted for back-compat with old callers
    but ignored (see commentary in extractor.extract_all_holdings).

    Returns:
        Tuple of (results, failed_batch_chunks, invariants). `invariants` is a
        dict with the row-count guard counts (suspect / retried / still_short
        chunk indexes) — {} on the sequential fallback path.
    """
    holdings_str = "\n".join(f"- {h}" for h in all_known_holdings)
    manager_context = _build_manager_context(manager, known_funds)
    # Multi-signal evidence block when the pipeline supplies it; otherwise the
    # single-anchor report-date block.
    report_date_context = (
        _build_date_evidence_context(date_evidence)
        if date_evidence
        else _build_report_date_context(report_date)
    )
    chunk_pairs = _chunk_pairs(document_text)
    model = model or CLAUDE_MODEL

    print("Trying batch API for table extraction...")
    results, failed, invariants = _extract_batch(
        chunk_pairs, holdings_str,
        progress_callback=progress_callback,
        manager_context=manager_context,
        report_date_context=report_date_context,
        model=model,
    )
    if results is not None:
        return results, failed, invariants

    print("Batch API failed, falling back to sequential processing...")
    return _extract_sequential(
        chunk_pairs, holdings_str,
        progress_callback=progress_callback,
        manager_context=manager_context,
        report_date_context=report_date_context,
        model=model,
    ), 0, _empty_guard()


def _build_chunks(document_text: str) -> list[str]:
    """Split document into chunks at PAGE BOUNDARIES to preserve table integrity.

    Docling outputs `<!-- image -->` at page breaks (header logos/images).
    We split on these markers and group consecutive pages into chunks up to
    MAX_TABLE_CHUNK_CHARS. This guarantees we never cut a table in half, and
    keeps each chunk small enough that re-emitting its tables stays under the
    output-token cap (see MAX_TABLE_CHUNK_CHARS note above).

    Fallback: if no page markers exist, splits on paragraph boundaries but
    ensures we never cut inside a markdown table (lines starting with |).
    """
    import re

    max_chunk_chars = MAX_TABLE_CHUNK_CHARS

    # Primary strategy: split on page markers
    if '<!-- image -->' in document_text:
        pages = re.split(r'(?=<!-- image -->)', document_text)
        pages = [p for p in pages if p.strip()]
    else:
        # Fallback: split into "blocks" separated by double newlines,
        # but keep consecutive table lines (|...) together as one block.
        blocks = []
        current_block = []
        for line in document_text.split("\n"):
            is_table_line = line.strip().startswith("|") or line.strip().startswith("|-")
            prev_is_table = current_block and (
                current_block[-1].strip().startswith("|") or
                current_block[-1].strip().startswith("|-")
            )
            # If we hit a blank line outside a table, that's a block boundary
            if not line.strip() and not prev_is_table:
                if current_block:
                    blocks.append("\n".join(current_block))
                    current_block = []
                continue
            current_block.append(line)
        if current_block:
            blocks.append("\n".join(current_block))
        pages = blocks

    if not pages:
        return [document_text]

    chunks = []
    current_chunk = []
    current_len = 0

    for page in pages:
        page_len = len(page)
        if current_len + page_len > max_chunk_chars and current_chunk:
            chunks.append("\n\n".join(current_chunk) if '<!-- image -->' not in document_text else "".join(current_chunk))
            current_chunk = []
            current_len = 0
        current_chunk.append(page)
        current_len += page_len

    if current_chunk:
        chunks.append("\n\n".join(current_chunk) if '<!-- image -->' not in document_text else "".join(current_chunk))

    return chunks


# ---------------------------------------------------------------------------
# Section splitting: used by report-date detection (extraction/dates.py) to
# read section headings. A section starts at a markdown heading and persists
# across page markers.
# ---------------------------------------------------------------------------

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")


def _is_table_row(s: str) -> bool:
    return s.startswith("|")


def _is_table_separator(s: str) -> bool:
    """A markdown table rule line: only |, -, :, spaces (and at least one -)."""
    return bool(s) and set(s) <= set("|-: ") and "-" in s


def _table_starts_soon(lines: list[str], j: int, look: int = 3) -> bool:
    """True if the next meaningful line at/after index j is a table row."""
    seen = 0
    while j < len(lines) and seen < look:
        t = lines[j].strip()
        if t == "<!-- image -->" or not t:
            j += 1
            continue
        return _is_table_row(t)
    return False


def _split_into_sections(document_text: str) -> list[dict]:
    """Split markdown into sections. A section starts at a `##`-style heading and
    persists across page markers. When the doc has < 2 real headings, falls back
    to pseudo-headings: a short non-table line immediately followed by a table."""
    lines = document_text.split("\n")
    real_headings = sum(1 for ln in lines if _HEADING_RE.match(ln.strip()))
    use_pseudo = real_headings < 2

    sections: list[dict] = []

    def new_section(title):
        return {"title": title, "caption": [], "lines": [], "n_rows": 0}

    cur = new_section(None)

    def flush():
        if cur["lines"] or cur["n_rows"]:
            sections.append(cur)

    i, n = 0, len(lines)
    while i < n:
        raw = lines[i]
        s = raw.strip()
        if s == "<!-- image -->":
            i += 1
            continue
        m = _HEADING_RE.match(s)
        if m:
            flush()
            cur = new_section(m.group(2).strip())
            i += 1
            continue
        if (use_pseudo and s and not _is_table_row(s) and len(s) <= 80
                and cur["n_rows"] > 0 and _table_starts_soon(lines, i + 1)):
            # A new table starting under a caption-style title (no markdown heading).
            flush()
            cur = new_section(s)
            i += 1
            continue
        if _is_table_row(s):
            cur["lines"].append(raw)
            if not _is_table_separator(s):
                cur["n_rows"] += 1
        else:
            if s and cur["n_rows"] == 0 and len(cur["caption"]) < 2 and len(s) <= 120:
                cur["caption"].append(s)
            cur["lines"].append(raw)
        i += 1
    flush()
    return sections


def _chunk_pairs(document_text: str) -> list[tuple[str, str]]:
    """Return [(chunk_text, chunk_context_block), ...] for the batch extractor.

    Page-grouped chunks (see `_build_chunks`); the context block is empty.
    """
    return [(c, "") for c in _build_chunks(document_text)]


def _parse_response(text: str) -> list[dict]:
    """Parse Claude JSON response."""
    text = text.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        text = "\n".join(lines[1:-1])

    try:
        results = json.loads(text)
        print(f"  Extracted table data for {len(results)} holdings")
        return results
    except json.JSONDecodeError:
        pass

    # Attempt repair: extract individual JSON objects
    results = _extract_json_objects(text)
    if results:
        print(f"  Extracted table data for {len(results)} holdings (repaired JSON)")
        return results

    print(f"  Failed to parse table extraction response as JSON")
    print(f"  Response preview: {text[:500]}")
    return []


def _extract_json_objects(text: str) -> list[dict]:
    """Extract individual JSON objects from a potentially malformed array."""
    results = []
    depth = 0
    start = None
    in_string = False
    escape_next = False

    for i, ch in enumerate(text):
        if escape_next:
            escape_next = False
            continue
        if ch == '\\':
            if in_string:
                escape_next = True
            continue
        if ch == '"' and not escape_next:
            in_string = not in_string
            continue
        if in_string:
            continue
        if ch == '{':
            if depth == 0:
                start = i
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0 and start is not None:
                obj_str = text[start:i + 1]
                try:
                    obj = json.loads(obj_str)
                    if isinstance(obj, dict) and "holding_name_extracted" in obj:
                        results.append(obj)
                except json.JSONDecodeError:
                    pass
                start = None

    return results


def _extract_batch(
    chunk_pairs: list[tuple[str, str]],
    holdings_str: str,
    progress_callback: Optional[Callable] = None,
    manager_context: str = "",
    report_date_context: str = "",
    model: str | None = None,
) -> list[dict] | None:
    """Extract table data using the Message Batches API.

    `chunk_pairs` is a list of (chunk_text, chunk_context_block).
    """
    model = model or CLAUDE_MODEL
    client = get_client()
    print(f"Split document into {len(chunk_pairs)} chunks (large, table-preserving), submitting as batch...")

    if progress_callback:
        progress_callback(0, len(chunk_pairs))

    # Render the cacheable prefix once — identical for every chunk in the batch.
    static_text = TABLE_EXTRACTION_PROMPT_STATIC.format(
        manager_context=manager_context,
        report_date_context=report_date_context,
        known_holdings=holdings_str,
    )
    requests = []
    for i, (chunk, chunk_context) in enumerate(chunk_pairs):
        content = cached_content_blocks(
            static_text,
            TABLE_EXTRACTION_PROMPT_TAIL.format(
                chunk_context=chunk_context, document_text=chunk
            ),
        )
        requests.append({
            "custom_id": f"chunk-{i}",
            "params": {
                "model": model,
                "max_tokens": TABLE_MAX_OUTPUT_TOKENS,
                **thinking_kwargs(model),
                "messages": [{"role": "user", "content": content}],
            },
        })

    # Pre-warm the shared prefix (best-effort; never raises). The row-count
    # guard reuses this `requests` list for resubmission, so its block-structured
    # content carries through unchanged.
    prewarm_prompt_cache(client, model, static_text)

    # Submit batch with retry logic
    results_by_id, failed = submit_and_poll(
        client=client,
        requests=requests,
        parse_fn=_parse_response,
        label="Table extraction",
        progress_callback=progress_callback,
    )

    if results_by_id is None:
        return None, failed, _empty_guard()

    # ── Row-count guard ─────────────────────────────────────────────────────
    # A chunk that succeeded at the API level but returned far fewer rows than
    # its source markdown holds is the known silent-partial failure. Count
    # candidate rows per chunk, flag the short ones, re-run them ONCE, and keep
    # whichever attempt returned more rows.
    guard = _row_count_guard(
        client, chunk_pairs, requests, results_by_id, parse_fn=_parse_response
    )

    all_results = []
    for i in range(len(chunk_pairs)):
        chunk_results = results_by_id.get(f"chunk-{i}", [])
        all_results.extend(chunk_results)

    print(f"Batch complete: {len(all_results)} total table extractions")
    if guard["suspect"]:
        print(f"  Row-count guard: {len(guard['suspect'])} suspect chunk(s) "
              f"{guard['suspect']}; retried {len(guard['retried'])}; "
              f"{len(guard['still_short'])} still short {guard['still_short']}")
    return all_results, failed, guard


def _empty_guard() -> dict:
    return {"suspect": [], "retried": [], "still_short": []}


def _row_count_guard(client, chunk_pairs, requests, results_by_id, parse_fn) -> dict:
    """Detect + retry chunks that returned suspiciously few rows.

    For each chunk: count candidate data rows in the SOURCE markdown and the
    extracted rows returned. When source rows >= GUARD_MIN_ROWS and extracted <
    GUARD_SHORT_RATIO * source, the chunk is suspect → re-run once (same
    request), keeping whichever attempt yielded MORE rows. Mutates
    `results_by_id` in place with the better result. Returns
    {suspect, retried, still_short} lists of chunk indexes.
    """
    req_by_id = {r["custom_id"]: r for r in requests}
    suspect: list[int] = []
    retry_requests: list[dict] = []
    for i, (chunk_text, _ctx) in enumerate(chunk_pairs):
        cid = f"chunk-{i}"
        src_rows = count_table_data_rows(chunk_text)
        got = len(results_by_id.get(cid, []))
        if src_rows >= GUARD_MIN_ROWS and got < GUARD_SHORT_RATIO * src_rows:
            suspect.append(i)
            print(f"  ⚠ chunk-{i} suspect: extracted {got} rows vs {src_rows} "
                  f"candidate source rows (<{int(GUARD_SHORT_RATIO*100)}%) — retrying")
            if cid in req_by_id:
                retry_requests.append(req_by_id[cid])

    if not retry_requests:
        return {"suspect": suspect, "retried": [], "still_short": []}

    retry_results = resubmit_chunks(
        client, retry_requests, parse_fn=parse_fn, label="Table extraction row-guard retry"
    )

    retried: list[int] = []
    still_short: list[int] = []
    for i in suspect:
        cid = f"chunk-{i}"
        if cid not in retry_results:
            still_short.append(i)
            continue
        retried.append(i)
        old = results_by_id.get(cid, [])
        new = retry_results[cid]
        if len(new) > len(old):
            results_by_id[cid] = new
        # Re-evaluate against the source floor after keeping the better attempt.
        kept = max(len(old), len(new))
        src_rows = count_table_data_rows(chunk_pairs[i][0])
        if kept < GUARD_SHORT_RATIO * src_rows:
            still_short.append(i)
    return {"suspect": suspect, "retried": retried, "still_short": still_short}


def _extract_sequential(
    chunk_pairs: list[tuple[str, str]],
    holdings_str: str,
    progress_callback: Optional[Callable] = None,
    manager_context: str = "",
    report_date_context: str = "",
    model: str | None = None,
) -> list[dict]:
    """Extract table data sequentially. Fallback when batch API is down.

    `chunk_pairs` is a list of (chunk_text, chunk_context_block).
    """
    model = model or CLAUDE_MODEL
    client = get_client()
    print(f"Sequential processing: {len(chunk_pairs)} chunks")

    if progress_callback:
        progress_callback(0, len(chunk_pairs))

    # Render the cacheable prefix once — sequential calls read the same cache
    # entry across chunks.
    static_text = TABLE_EXTRACTION_PROMPT_STATIC.format(
        manager_context=manager_context,
        report_date_context=report_date_context,
        known_holdings=holdings_str,
    )
    all_results = []
    for i, (chunk, chunk_context) in enumerate(chunk_pairs):
        if i > 0:
            wait_secs = 65
            print(f"  Waiting {wait_secs}s for rate limit reset...")
            if progress_callback:
                progress_callback(i, len(chunk_pairs), waiting=True, wait_seconds=wait_secs)
            time.sleep(wait_secs)

        print(f"Processing chunk {i + 1}/{len(chunk_pairs)} ({len(chunk)} chars)...")
        if progress_callback:
            progress_callback(i + 1, len(chunk_pairs))

        content = cached_content_blocks(
            static_text,
            TABLE_EXTRACTION_PROMPT_TAIL.format(
                chunk_context=chunk_context, document_text=chunk
            ),
        )

        message = client.messages.create(
            model=model,
            max_tokens=TABLE_MAX_OUTPUT_TOKENS,
            **thinking_kwargs(model),
            messages=[{"role": "user", "content": content}],
        )
        chunk_results = _parse_response(response_text(message))
        all_results.extend(chunk_results)

    print(f"Sequential complete: {len(all_results)} total table extractions")
    return all_results
