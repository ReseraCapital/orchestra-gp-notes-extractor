"""Claude API extraction of GP commentary from parsed PDF text.

Single-pass strategy: sends the PDF once with ALL known holdings across
all assets. Uses the Batch API for concurrent chunk processing (faster + 50% cheaper).
"""

import json
import os
import time
from typing import Callable, Optional

import anthropic

from gp_notes.llm.utils import thinking_kwargs

from gp_notes.llm.batch import submit_and_poll
from gp_notes.config import BATCH_POLL_INTERVAL, CLAUDE_MODEL
from gp_notes.llm.utils import (
    cached_content_blocks,
    prewarm_prompt_cache,
    response_text,
    temperature_kwargs,
)


def get_client() -> anthropic.Anthropic:
    """Get an Anthropic client from the ANTHROPIC_API_KEY env var."""
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        raise ValueError("ANTHROPIC_API_KEY environment variable not set")
    return anthropic.Anthropic(api_key=api_key, timeout=120.0, max_retries=2)


EXTRACTION_PROMPT = """\
You are an expert analyst extracting company-specific GP (General Partner) commentary
from a private equity investor report. The report may cover MULTIPLE funds managed
by the same GP (e.g., Fund VI, Fund VII, Fund VIII, Fund IX, Co-investment Fund),
or fund variants like Master/Feeder/Onshore/Offshore vehicles of the same fund.

## Context: What GP Investor Reports Look Like

These reports typically contain:
- **Quarterly/Annual Letters**: The GP's narrative update to LPs (Limited Partners)
- **Portfolio Company Updates**: Per-company sections discussing performance, strategy,
  key events, management changes, market conditions, and outlook
- **Investment Activity**: New investments, follow-on investments, realizations/exits
- **Fund Performance Summaries**: Tables with IRR, MOIC, NAV, capital deployed
- **Financial Statements**: Capital accounts, fee schedules, balance sheets
- **Portfolio Company Financials**: Revenue, EBITDA, margins in tabular form

Your job is to capture EVERY mention of a SPECIFIC portfolio company — whether it's a
full paragraph of commentary, a brief sentence, or just data in a table. Do not skip
companies even if the mention is short.

IMPORTANT: Only extract commentary that mentions a SPECIFIC portfolio company by name.

DO extract (these mention a specific company):
- "<Fund X> realized $21M from a dividend from <Company A>, a provider of..." → YES, extract for Company A
- "<Fund X> received proceeds primarily through dividends from <Company A>, <Company B>, and <Company C>" → YES, extract a row for EACH company
- "<Company A> grew revenue and earnings over the trailing twelve months" → YES
- A single paragraph may mention MULTIPLE companies — extract for EACH company named
- "Portfolio Realizations" sections that describe dividends, exits, or proceeds from named companies → YES
- Bullet points that name a company → YES, extract each bullet as a separate holding:
    "- <Company A>'s value increased by 4.8% on a 16.3% increase in EBITDA..." → YES
    "- <Company B>'s value increased by 26.7%..." → YES
    "- During Q3, <Company C> acquired <Company D> for $40M..." → YES (about Company C)
    "- <Company E> acquired 23 insurance agencies for $446.7M..." → YES
- ANY line that names a specific company and describes its performance, acquisitions,
  valuation changes, dividends, exits, or any activity is holding-level commentary
- **Per-company performance tables**: if a table has a Company column followed by IRR /
  MOIC / Gross Multiple / fair value, extract one row PER company even when other
  columns show fund-level aggregates. Skip only rows with empty company or aggregate
  labels like "Total", "Fund Total", "Portfolio Aggregate".

Do NOT extract (these are ONLY about the fund, no company named):
- "Fund IX had a net IRR of 10.7% and net MOI of 1.7x" → NO, no company named
- "The Fund had no investment activity during Q3" → NO, fund-level only
- "Direct impacts from tariffs to the fund are low" → NO, no company named
- Fee schedules, capital account summaries, fund administrative notes → NO

{manager_context}{report_date_context}## Known Holdings

These are the portfolio companies we are tracking (from our database):
{known_holdings}

## Extraction Instructions

1. **Find EVERY portfolio company mentioned** in the document, across ALL funds.
   Extract from ALL of these — not just narrative sections:
   - "Portfolio Company Updates" / "Investment Updates" (richest commentary)
   - "Significant Developments" / "Notable Events"
   - Quarterly letters (top performers, underperformers, new deals)
   - "Realizations" / "Exit Activity"
   - Portfolio summary tables (company names + financial data)
   - Fund status sections that mention specific companies
   - Capital account schedules listing companies
   - Even a single sentence mentioning a company is worth extracting

2. **Extract ALL available information for each company**. Include any of these if present:
   - Performance discussion (revenue growth, EBITDA trends, margin changes)
   - Operational updates (management changes, strategic pivots, M&A activity)
   - Market/industry context the GP provides
   - Valuation commentary (write-ups, write-downs, fair value changes)
   - Exit/realization notes (IPO plans, sale processes, distributions)
   - Outlook or forward-looking statements
   - Any risks, challenges, or concerns the GP mentions
   - Even brief mentions like "Company X was acquired in Q3" — capture it
   - If only financial data exists (no prose), still extract with empty commentary

3. **Determine the valuation date** from the section's local context. Common formats:
   - "Q3 2024" / "Q4 2025"
   - "September 30, 2024" / "9/30/24" / "9/30/2024"
   - "As of June 30, 2025" / "As of Sept. 30, 2025"
   - "For the period ending March 31, 2025"
   - "Year to Date Through 6/30/2025"
   - "MARK-TO-MARKET December 31, 2025"
   Always emit YYYY-MM-DD using the relevant **quarter-end** date. If a date appears
   without a year (e.g., "December 31"), infer the year from the document header or
   the report period given to you above. For multi-period documents (multiple
   quarters or years stacked together), use the date stated in EACH SECTION's
   header for items found in that section — not the document cover date.

4. **Identify the fund**. Look for fund names in section headers, table headers, or
   surrounding context (e.g., "Fund IX Portfolio Update", "Capital Account – Fund VIII").
   The same company may appear in multiple funds — extract separately for each.
   - **Fund variants**: if the fund is qualified by Master/Feeder/Onshore/Offshore/
     "-A"/"-P"/Global/USD/EUR/Co-Investment, emit the FULL qualified name (e.g.
     "Fund VIII Lux Master", not just "Fund VIII"). Downstream consolidation
     handles variant collapsing — your job is faithful preservation of what the
     document says.

5. **Company names may differ** from our database. The PDF might use:
   - Brand names ("IVC Evidensia" → DB may have "Independent Vetcare, Ltd.")
   - Short names / acronyms ("CPP" → "Consolidated Precision Products Corp.")
   - Former names or parent company names
   - Names with footnote markers (strip them: "Acme Co.¹" → "Acme Co.")
   Extract the name exactly as it appears (minus footnote markers) — we match later.

6. **Separate narrative from tables**:
   - "commentary": ONLY the GP's written prose — qualitative discussion, opinions,
     analysis. This is the human-written insight.
   - "table_data": Any structured numerical data, financial tables, performance
     metrics in tabular form. Preserve the formatting. Set to null if none.
   - If a section is ONLY a table with no narrative, still extract it with
     empty commentary and the table in "table_data".

7. **Classify holding_status** for each row. This tells us whether the fund
   still holds any position in the company. Accuracy matters — downstream
   systems use this to decide whether to expect the company in our DB.

   Three values: "current" | "fully_realized" | "unknown".

   - "current" — the fund still holds ANY position. Includes:
       - Partial exits where some proceeds were realized but a stake remains
       - Dividend recapitalizations (capital returned via debt refi, equity intact)
       - Post-IPO retained shares, lock-ups, scheduled secondary tranches
       - Minority sales (sold X% but retained the rest)
       - Rolled equity into a continuation vehicle / new sponsor

   - "fully_realized" — the fund has ZERO remaining position. Apply ONLY with
     explicit evidence (see below). Default away from this label when in doubt.

   - "unknown" — the document is silent or ambiguous. PREFER this over guessing.

   ### Required evidence for "fully_realized"

   Need at least ONE of these AND no contradicting evidence:

   A. Explicit zero-position phrasing about THIS fund:
      - "fully exited [its remaining/entire] stake/position/interest"
      - "fully disposed of its interest"
      - "fully realized" (about this specific company)
      - "marking a full realization of [Company]"
      - "completed the sale of [Company] to [Buyer]" with NO retention follow-up
      - "sold our entire/remaining stake"
      - "distributed all [remaining] shares to LPs"

   B. Section structure (only when unambiguous):
      - Company appears under a heading like "Realized Investments",
        "Fully Realized Investments", "Exited Investments", or "Realizations
        to Date" — AND nothing elsewhere in the chunk references a current
        position for the same company
      - In a Realized/Unrealized summary table: Realized Value > 0 AND
        Unrealized Value (or Fair Value of remaining position) = 0

   A "Realizations" section that mixes full and partial exits is NOT
   sufficient on its own — read the per-company row.

   ### Contradicting evidence — if ANY appears, do NOT use "fully_realized"

   - "continues to own", "retains", "remaining stake", "remaining shares"
   - "while retaining [upside/exposure/stake]"
   - "rolled [equity/proceeds]", "rolled a portion"
   - "partial sale", "partial realization", "partial exit", "minority sale"
   - "sold a portion", "sold X% [stake/interest]" (without "remaining ~0%")
   - "secondary sale/offering" with share counts implying retention
   - "dividend recapitalization" / "dividend recap" / "recapitalization"
     (unless paired with explicit full-exit language)
   - Same company also appears in a current/unrealized table or top-holdings list
   - In summary tables: Unrealized/Fair Value of remaining position > 0
   - Footnote: "still held as of [date] but had distributed proceeds in excess
     of cash invested" — this includes STILL-HELD companies; NOT a full-exit signal

   ### Default to "unknown" when

   - Mention is in a Schedule of Investments / Capital Account Statement with
     no per-company narrative
   - Mention is brief market/industry commentary, not fund-position context
   - Past-tense reference is retrospective ("first invested in 2015") with no
     explicit current-status update
   - Phrasing is ambiguous: "continues to perform well", "had a strong quarter",
     "was a top contributor" — without explicit ownership/exit language
   - You'd have to infer status from tone or tense alone

   ### Report-period anchoring (CRITICAL)

   `holding_status` describes the fund's position AS OF THE REPORT DATE, not
   future or pending events. A pending or post-period exit does NOT make a
   holding "fully_realized" for THIS report — it stays "current" until the
   exit closes within the report period.

   Phrases that signal a post-period or pending event (still "current"):
   - "Subsequent to quarter-end" / "Subsequent to period-end" / "Subsequent
     events" / "Post-quarter activity"
   - "On [DATE]" where DATE is AFTER the report period ending date given to
     you in the Report Period context block above
   - "Has entered into a definitive agreement to sell" / "Pending sale" /
     "Sale is expected to close" / "Announced sale"
   - "Signed but not yet closed"
   - Forward-looking language: "will be acquired", "expected to close in [Q]"

   Apply this BEFORE applying the "fully_realized" evidence rules. If the
   exit language is anchored to a date after the report period, classify as
   "current" — even if the document uses "fully exited" phrasing about that
   future event. The exit becomes "fully_realized" only in the NEXT period's
   report.

   Example: a 2025-Q4 report (period ending 2025-12-31) saying "Subsequent
   to quarter-end, on January 30, 2026, Company X was acquired and the fund
   fully exited its remaining 30% stake" → classify Company X as "current"
   (still held as of 2025-12-31). The Q1 2026 report would classify it
   "fully_realized".

   Example: a 2025-Q4 report saying "On December 23, 2025, Company Y was
   acquired and the fund fully exited its remaining 40% stake" →
   "fully_realized" (Dec 23 is within Q4).

   ### Anti-hallucination rules

   1. Filling in `realized_proceeds` or `exit_date` does NOT mean fully_realized.
      Partial sales, dividend recaps, and IPO secondaries all generate realized
      proceeds while the fund retains the position. Treat `holding_status` as a
      separate judgment from those fields.
   2. IPO is rarely a full exit. Most VC/growth funds retain shares post-IPO.
      Classify post-IPO mentions as "current" unless the document explicitly
      says all shares were distributed or the entire position was sold.
   3. "Was acquired by [Buyer]" is past tense but may hide rolled equity. If
      you see "rolled a portion", "remains a minority investor", or "current
      unrealized value" anywhere in the same context, classify as "current".
   4. Escrow/earnout retention does NOT block fully_realized — these are
      indemnity holdbacks, not equity. "Fully exited with potential additional
      escrow proceeds" → fully_realized.
   5. Multi-fund managers: when a sentence specifies WHICH fund exited
      (e.g. "HFCP VII fully disposed... HFCP VIII retained"), classify based
      on the fund THIS row is about, not the manager firm overall.
   6. "Exited" can refer to management/board exit, not fund exit. Confirm the
      subject is the fund.
   7. Past tense alone is insufficient. "Was a top performer" could describe
      an ongoing position — default to "unknown" if no clearer signal.

   When uncertain, output "unknown". Over-committing is worse than "unknown".

## Completeness Requirements (CRITICAL — do not skip)

Be exhaustive. Under-reporting is the most common failure — actively counteract it.

1. ENUMERATE EVERY COMPANY. Work through the section top to bottom and emit one
   entry for EACH specific company named — including brief, one-line, or
   table-only mentions. If a section discusses 8 companies, return at least 8
   entries. Never stop early and never omit a company because the section is long
   or its mention is short.

2. CAPTURE THE FULL NARRATIVE, not just the headline numbers. For each company,
   `commentary` MUST include every one of the following that appears in the text
   — do NOT condense or summarize these away:
   - Investment thesis / why the fund owns it / competitive positioning
     (market share, customer retention, revenue mix, moat, sole-source status)
   - Strategic and operational updates (new products, facilities, add-on
     acquisitions, management changes, geographic/segment expansion)
   - Financing & capital-structure events — refinancings, covenant amendments or
     breaches, bridge loans, dividend recapitalizations, sell-downs / secondary
     sales, add-on financing, leverage changes — WITH their specifics (amounts,
     dates, rates, terms)
   - Forward outlook and catalysts (expected margin recovery, planned exit /
     monetization, public-listing plans, guidance), and whether a headwind is
     one-time vs ongoing
   - Quantitative operating detail: capture EVERY specific figure the GP
     gives — revenue and EBITDA and their growth %, margin changes INCLUDING
     basis-point moves, unit/output/capacity volumes and increases, backlog
     or bookings, leverage / net-debt levels and covenant thresholds,
     facility sizes, and headcount or SPECIFIC management hires by title
     (new CEO / CFO / CHRO / CIO / board members). Do not round these away
     or drop them as 'detail'.
   - Risks, challenges, and negative developments the GP notes
   Preserve the GP's specific facts verbatim (figures, dates, %, names). Err on
   the side of over-including detail rather than dropping it.

3. Do NOT merge two companies into one entry, and do NOT fold a sub-brand or
   acquired business into its parent unless the document itself treats them as
   one — if the GP discusses them separately, emit separate entries.

4. UNIFORM DEPTH ACROSS A LONG LIST. If this section names many companies
   (10, 20, 30+), give EACH the SAME depth as the first — apply point 2 in
   full to every company. Do not abbreviate, summarize, or thin out later
   entries because the list is long.

5. This chunk is one part of a larger report and almost always contains
   portfolio companies. Return an empty array ONLY when the chunk is purely
   non-company text (cover page, table of contents, legal disclaimer, or
   fund-level-only financials with no company named). If you see ANY company
   name with data or discussion, you MUST extract it — never return [] for a
   chunk that contains company content.

## Narrative Fidelity (CRITICAL — governs the `commentary` field)

- When the GP has WRITTEN NARRATIVE PROSE about a company, reproduce it VERBATIM.
  Do NOT reword, paraphrase, summarize, or restructure the GP's own sentences —
  keep their exact wording, phrasing, figures, and order. Copy, don't rewrite.
- NEVER add your own opinion, assessment, or characterization of the company. Do
  not insert judgement words the GP did not write — e.g. "strong performance",
  "underperformance", "well positioned", "concerning", "attractive", "solid",
  "robust", "healthy", "impressive", "signals distress". Include evaluative
  language ONLY when it is the GP's own wording, kept verbatim.
- Turning tabular/structured data into plain descriptive text is ALLOWED (e.g.
  stating a property's size, location, or occupancy read from a table). That is
  acceptable and is NOT rewording — describe it factually and neutrally, and add
  no judgement of your own.

## Output Format

Return a JSON array. Each element:
- "holding_name_extracted": company name exactly as it appears in the PDF
- "fund_name_extracted": fund name if identifiable (full qualified name, including any Master/Feeder/Onshore/Offshore/-A/-P suffix), or null
- "commentary": the GP's narrative commentary (prose only, no raw tables)
- "table_data": associated tabular/numerical data (null if none)
- "valuation_date_extracted": valuation date in YYYY-MM-DD format (quarter-end)
- "confidence": your confidence in the extraction (0.0 to 1.0)
- "section_title": the section/heading where this was found
- "initial_entry_date": date the fund first invested in this company (YYYY-MM-DD), or null
- "fund_investment": total fund investment amount (as string with currency, e.g., "$50.0M"), or null
- "realized_proceeds": total realized proceeds (as string with currency), or null
- "revenue_growth": revenue growth rate (as string, e.g., "15.2%"), or null
- "earnings_growth": earnings/EBITDA growth rate (as string, e.g., "8.5%"), or null
- "gross_moi": gross multiple on invested capital (as string, e.g., "2.3x"), or null
- "gross_irr": gross IRR (as string, e.g., "25.1%"), or null
- "exit_date": date of exit/realization (YYYY-MM-DD), or null if not exited
- "holding_status": one of "current" | "fully_realized" | "unknown" — see rules above
- "holding_status_reason": one short sentence (≤ 200 chars) quoting or paraphrasing
  the specific evidence from the document. REQUIRED. For "unknown", state what
  signal was missing (e.g. "table-only mention; no status language").

These financial fields are often found in portfolio summary tables, deal sheets,
or investment activity sections. Extract them if present, leave as null if not found.

Output discipline: return ONLY the JSON array. No preamble, no commentary, no code
fences. Your response must start with `[` and end with `]`. If no holdings commentary
is found in this section, return exactly: []

Document text:
{document_text}
"""


# Prompt-caching split. The static prefix (everything before {document_text}:
# the fixed instructions + manager context + report-date context + full
# known-holdings list) is identical for every chunk and both passes, so we
# render it ONCE per batch and cache it. Only the per-chunk document text
# varies. Splitting the existing template at the placeholder guarantees the
# concatenation STATIC + TAIL is byte-identical to the original prompt.
_EXTRACTION_SPLIT = EXTRACTION_PROMPT.split("{document_text}")
assert len(_EXTRACTION_SPLIT) == 2, (
    "EXTRACTION_PROMPT must contain exactly one {document_text} placeholder"
)
EXTRACTION_PROMPT_STATIC = _EXTRACTION_SPLIT[0]
EXTRACTION_PROMPT_TAIL = "{document_text}" + _EXTRACTION_SPLIT[1]


def _build_manager_context(manager: str | None, known_funds: list[str] | None) -> str:
    """Build the optional Manager Context block for the extraction prompt.

    Each PDF corresponds to exactly one manager (e.g. "Arbor"). When
    sub-sections of the document mention only generic fund labels like
    "Fund V" (no manager prefix), the extractor uses this context to fully
    qualify the fund name in `fund_name_extracted`."""
    if not manager:
        return ""
    funds_block = ""
    if known_funds:
        funds_str = "\n".join(f"- {f}" for f in known_funds)
        funds_block = (
            f"\nKnown {manager} funds in our database (use these exact names "
            f"in `fund_name_extracted` when you can resolve a fund):\n"
            f"{funds_str}\n"
        )
    return (
        f"## Manager Context\n"
        f"This PDF is from a SINGLE manager: \"{manager}\". Every fund\n"
        f"discussed anywhere in this document belongs to {manager}.\n"
        f"If a section uses only a generic label like \"Fund V\" or\n"
        f"\"Co-Investment Fund VIII\" without the manager prefix, treat\n"
        f"it as a {manager} fund and emit the corresponding fully-qualified\n"
        f"name in `fund_name_extracted` (use a known fund name from the\n"
        f"list below when one matches).\n"
        f"{funds_block}\n"
    )


def _build_report_date_context(report_date: str | None) -> str:
    """The PDF's report-period date is the AUTHORITATIVE valuation date.
    Without this, the extractor often picks a prior-year column from
    Y/Y comparison tables (e.g. emits "2024-12-31" for a 2025-Q4 report).
    """
    if not report_date:
        return ""
    return (
        f"## Report Period\n"
        f"This PDF is the quarterly/annual report for the period ending\n"
        f"**{report_date}**. Use {report_date} as `valuation_date_extracted`\n"
        f"for EVERY extraction unless a specific table explicitly says it\n"
        f"covers a different reporting period (rare). If a table shows\n"
        f"prior-year comparisons (\"YTD 3/31/2024\" alongside \"YTD 3/31/2025\"),\n"
        f"the table belongs to the report's reporting period — emit\n"
        f"{report_date}, NOT the prior-year column.\n\n"
    )


def _build_date_evidence_context(ev: dict | None) -> str:
    """Multi-signal reporting-period block: surface ALL date signals and let
    the model pick the period each section actually reports on.

    Used instead of the single-anchor `_build_report_date_context` whenever
    the pipeline supplies `date_evidence`. No single signal is reliable on its
    own — a mislabeled filename ("2023.03.31" on a Q1-2024 report) is corrected
    by the section headings, while an "Investor Letter 2026-Q1" whose body
    reports December 31 2025 is corrected by the body scan — so we present
    filename / dominant-heading / body-scan dates and defer to the content.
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
        "each section actually reports on. The document content is authoritative; the "
        "signals below are only hints to disambiguate when a date is implicit:\n"
        f"{signals}\n"
        "Rules:\n"
        "- Prefer a section's own \"as of …\" / \"Q_ 20__\" / \"period ended …\" heading "
        "over the filename when they disagree.\n"
        "- If a table shows prior-year comparison columns (e.g. \"3/31/2024\" beside "
        "\"3/31/2025\"), emit the CURRENT reporting period, NOT the prior-year column.\n"
        "- Do NOT use \"subsequent to quarter-end\" event dates as the valuation date.\n\n"
    )


def extract_all_holdings(
    document_text: str,
    all_known_holdings: list[str],
    all_valuation_dates: list[str] | None = None,  # kept for back-compat; no longer used
    progress_callback: Optional[Callable] = None,
    manager: str | None = None,
    known_funds: list[str] | None = None,
    report_date: str | None = None,
    date_evidence: dict | None = None,
    model: str | None = None,
) -> tuple[list[dict], int]:
    """Extract commentary using dual-pass extraction in a single batch.

    `model` (None -> CLAUDE_MODEL) picks the extraction model per-run.

    `manager`, `known_funds`, `report_date` are optional context blocks.
    `report_date` (YYYY-MM-DD) anchors the valuation date so prior-year
    columns from Y/Y comparison tables don't get picked up by mistake.

    Note: `all_valuation_dates` is accepted for back-compat with old callers
    but ignored. Listing the database's existing valuation dates in the
    prompt was actively constraining (e.g. for clients with a single
    historical date in the holdings table, Claude would lock onto that
    date for every extraction). The prompt's instruction #3 (per-section
    date detection) plus `report_date_context` is sufficient.

    Returns:
        Tuple of (results, failed_batch_chunks).
    """
    holdings_str = "\n".join(f"- {h}" for h in all_known_holdings)
    manager_context = _build_manager_context(manager, known_funds)
    # Multi-signal evidence block when the pipeline supplies it; otherwise the
    # legacy single-anchor block (e.g. standalone/CLI callers).
    report_date_context = (
        _build_date_evidence_context(date_evidence)
        if date_evidence
        else _build_report_date_context(report_date)
    )

    model = model or CLAUDE_MODEL

    print("Trying dual-pass batch API for extraction...")
    results, failed = _extract_batch_dual(
        document_text, holdings_str,
        progress_callback=progress_callback,
        manager_context=manager_context,
        report_date_context=report_date_context,
        model=model,
    )
    if results is not None:
        return results, failed

    # Batch failed — fall back to sequential (single pass)
    print("Batch API failed, falling back to sequential processing...")
    return _extract_sequential(
        document_text, holdings_str,
        progress_callback=progress_callback,
        manager_context=manager_context,
        report_date_context=report_date_context,
        model=model,
    ), 0


def _extract_single(prompt: str) -> list[dict]:
    """Single synchronous extraction call."""
    client = get_client()
    message = client.messages.create(
        model=CLAUDE_MODEL,
        max_tokens=16384,
        **thinking_kwargs(CLAUDE_MODEL),
        **temperature_kwargs(CLAUDE_MODEL),
        messages=[{"role": "user", "content": prompt}],
    )
    return _parse_response(response_text(message))


def _parse_response(text: str) -> list[dict]:
    """Parse a Claude JSON response with robust error handling.

    Handles: markdown fencing, unescaped quotes in text fields,
    truncated responses, and other common JSON issues.
    """
    text = text.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        text = "\n".join(lines[1:-1])

    # Try direct parse first
    try:
        results = json.loads(text)
        print(f"  Extracted commentary for {len(results)} holdings")
        return results
    except json.JSONDecodeError:
        pass

    # Attempt repair: extract individual JSON objects from the array
    results = _extract_json_objects(text)
    if results:
        print(f"  Extracted commentary for {len(results)} holdings (repaired JSON)")
        return results

    print(f"  Failed to parse Claude response as JSON")
    print(f"  Response preview: {text[:500]}")
    return []


def _extract_json_objects(text: str) -> list[dict]:
    """Extract individual JSON objects from a potentially malformed array.

    Finds each {...} block at the top level of the array and parses them
    individually, skipping any that are malformed.
    """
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
                    # Try fixing common issues: unescaped quotes in values
                    fixed = _fix_json_string(obj_str)
                    try:
                        obj = json.loads(fixed)
                        if isinstance(obj, dict) and "holding_name_extracted" in obj:
                            results.append(obj)
                    except json.JSONDecodeError:
                        pass  # Skip this object
                start = None

    return results


def _fix_json_string(s: str) -> str:
    """Attempt to fix common JSON issues like unescaped quotes in values."""
    import re
    # Fix unescaped quotes inside string values: find "key": "value with "quotes" inside"
    # Strategy: replace quotes that aren't part of JSON structure with escaped quotes
    # This is a best-effort heuristic
    def fix_value(match):
        prefix = match.group(1)  # the key + ": "
        content = match.group(2)
        suffix = match.group(3)  # closing pattern
        # Escape any unescaped quotes in the content
        fixed_content = content.replace('"', '\\"')
        return prefix + fixed_content + suffix

    # Match string values and try to fix internal quotes
    # Pattern: "key": "...content..."  followed by , or } or newline+"
    s = re.sub(
        r'("(?:commentary|table_data|section_title|holding_name_extracted|fund_name_extracted)":\s*")(.*?)("(?:\s*[,}\]]))',
        fix_value,
        s,
        flags=re.DOTALL,
    )
    return s


def _build_chunks(document_text: str) -> list[str]:
    """Split document into chunks at PAGE BOUNDARIES for consistent extraction.

    Docling outputs `<!-- image -->` at page breaks. We split on these markers
    and group consecutive pages into chunks. This ensures we never cut a company
    section or paragraph in half, giving the model complete context.

    Fallback: if no page markers exist, splits on paragraph boundaries.
    """
    import re

    max_chunk_chars = 50_000  # ~12.5k tokens — smaller for better focus per chunk

    # Primary strategy: split on page markers
    if '<!-- image -->' in document_text:
        pages = re.split(r'(?=<!-- image -->)', document_text)
        pages = [p for p in pages if p.strip()]
    else:
        # Fallback: split on double newlines (paragraph boundaries)
        paragraphs = document_text.split("\n\n")
        pages = [p for p in paragraphs if p.strip()]

    if not pages:
        return [document_text]

    chunks = []
    current_chunk = []
    current_len = 0

    for page in pages:
        page_len = len(page)
        if current_len + page_len > max_chunk_chars and current_chunk:
            joiner = "" if '<!-- image -->' in document_text else "\n\n"
            chunks.append(joiner.join(current_chunk))
            current_chunk = []
            current_len = 0
        current_chunk.append(page)
        current_len += page_len

    if current_chunk:
        joiner = "" if '<!-- image -->' in document_text else "\n\n"
        chunks.append(joiner.join(current_chunk))

    return chunks


def _extract_batch_dual(
    document_text: str,
    holdings_str: str,
    progress_callback: Optional[Callable] = None,
    manager_context: str = "",
    report_date_context: str = "",
    model: str | None = None,
) -> list[dict] | None:
    """Dual-pass extraction in a single batch.

    Submits each chunk twice (pass-a and pass-b) in one batch call.
    Both passes run concurrently, then results are merged and deduped.
    """
    model = model or CLAUDE_MODEL
    client = get_client()
    chunks = _build_chunks(document_text)
    num_chunks = len(chunks)
    print(f"Split document into {num_chunks} chunks, submitting dual-pass batch ({num_chunks * 2} requests)...")

    if progress_callback:
        progress_callback(0, num_chunks * 2)

    # Build requests: each chunk submitted twice.
    # Pass A: temperature=0 (deterministic baseline)
    # Pass B: temperature=0.3 (slight variance to catch missed holdings)
    # Newer models (sonnet-5, opus-4-7+, fable) 400 on an explicit temperature,
    # so on those we send BOTH passes without it — the model's own sampling
    # provides the pass-to-pass variance the merge below relies on. The A/B
    # merge/dedup logic is unchanged regardless of model.
    pass_a_temp = temperature_kwargs(model, 0.0)
    pass_b_temp = temperature_kwargs(model, 0.3)
    # Render the cacheable prefix once — identical for every chunk and both
    # passes, so both passes share the same cache entry.
    static_text = EXTRACTION_PROMPT_STATIC.format(
        manager_context=manager_context,
        report_date_context=report_date_context,
        known_holdings=holdings_str,
    )
    requests = []
    for i, chunk in enumerate(chunks):
        content = cached_content_blocks(
            static_text, EXTRACTION_PROMPT_TAIL.format(document_text=chunk)
        )
        requests.append({
            "custom_id": f"chunk-{i}-a",
            "params": {
                "model": model,
                "max_tokens": 16384,
                **thinking_kwargs(model),
                **pass_a_temp,
                "messages": [{"role": "user", "content": content}],
            },
        })
        requests.append({
            "custom_id": f"chunk-{i}-b",
            "params": {
                "model": model,
                "max_tokens": 16384,
                **thinking_kwargs(model),
                **pass_b_temp,
                "messages": [{"role": "user", "content": content}],
            },
        })

    # Pre-warm the shared prefix so the first request reads the cache instead
    # of writing it (best-effort; never raises).
    prewarm_prompt_cache(client, model, static_text)

    # Submit batch with retry logic
    results_by_id, failed = submit_and_poll(
        client=client,
        requests=requests,
        parse_fn=_parse_response,
        label="Commentary dual-pass",
        progress_callback=progress_callback,
    )

    if results_by_id is None:
        return None, failed

    # Merge both passes
    pass_a = []
    pass_b = []
    for i in range(num_chunks):
        pass_a.extend(results_by_id.get(f"chunk-{i}-a", []))
        pass_b.extend(results_by_id.get(f"chunk-{i}-b", []))

    combined = pass_a + pass_b

    # Dedup exact duplicates
    seen = set()
    deduped = []
    for item in combined:
        key = (
            item.get("holding_name_extracted", ""),
            item.get("fund_name_extracted", ""),
            item.get("valuation_date_extracted", ""),
            (item.get("commentary", "") or "")[:200],
        )
        if key not in seen:
            seen.add(key)
            deduped.append(item)

    print(f"Dual-pass complete: {len(pass_a)} + {len(pass_b)} = {len(combined)} raw, "
          f"{len(deduped)} after dedup")
    return deduped, failed


def _extract_batch(
    document_text: str,
    holdings_str: str,
    progress_callback: Optional[Callable] = None,
    manager_context: str = "",
    report_date_context: str = "",
    model: str | None = None,
) -> list[dict]:
    """Extract from a long document using the Message Batches API (single pass).

    Kept as fallback. Submits all chunks as a batch — processes concurrently.
    """
    model = model or CLAUDE_MODEL
    client = get_client()
    chunks = _build_chunks(document_text)
    print(f"Split document into {len(chunks)} chunks, submitting as batch...")

    if progress_callback:
        progress_callback(0, len(chunks))

    # Build batch requests
    static_text = EXTRACTION_PROMPT_STATIC.format(
        manager_context=manager_context,
        report_date_context=report_date_context,
        known_holdings=holdings_str,
    )
    requests = []
    for i, chunk in enumerate(chunks):
        content = cached_content_blocks(
            static_text, EXTRACTION_PROMPT_TAIL.format(document_text=chunk)
        )
        requests.append({
            "custom_id": f"chunk-{i}",
            "params": {
                "model": model,
                "max_tokens": 16384,
                **thinking_kwargs(model),
                **temperature_kwargs(model),
                "messages": [{"role": "user", "content": content}],
            },
        })

    # Pre-warm the shared prefix (best-effort; never raises).
    prewarm_prompt_cache(client, model, static_text)

    # Submit batch
    batch = client.messages.batches.create(requests=requests)
    print(f"Batch submitted: {batch.id} ({len(requests)} requests)")

    # Poll for completion
    completed = 0
    while True:
        batch = client.messages.batches.retrieve(batch.id)
        new_completed = (batch.request_counts.succeeded +
                         batch.request_counts.errored +
                         batch.request_counts.expired +
                         batch.request_counts.canceled)

        if new_completed != completed:
            completed = new_completed
            print(f"  Batch progress: {completed}/{len(chunks)} "
                  f"(succeeded: {batch.request_counts.succeeded}, "
                  f"errored: {batch.request_counts.errored})")
            if progress_callback:
                progress_callback(completed, len(chunks))

        if batch.processing_status == "ended":
            break

        time.sleep(BATCH_POLL_INTERVAL)

    # Collect results in order
    results_by_id = {}
    for result in client.messages.batches.results(batch.id):
        if result.result.type == "succeeded":
            text = response_text(result.result.message)
            results_by_id[result.custom_id] = _parse_response(text)
        else:
            error_detail = getattr(result.result, 'error', None) or result.result
            print(f"  Chunk {result.custom_id} failed: {result.result.type} — {error_detail}")
            results_by_id[result.custom_id] = []

    # Check if all chunks errored
    if batch.request_counts.succeeded == 0:
        print("  All batch chunks errored — batch API may be down")
        return None  # Signal to caller to fall back to sequential

    # Merge in chunk order
    all_results = []
    for i in range(len(chunks)):
        chunk_results = results_by_id.get(f"chunk-{i}", [])
        all_results.extend(chunk_results)

    print(f"Batch complete: {len(all_results)} total holdings extracted")
    return all_results


def _extract_sequential(
    document_text: str,
    holdings_str: str,
    progress_callback: Optional[Callable] = None,
    manager_context: str = "",
    report_date_context: str = "",
    model: str | None = None,
) -> list[dict]:
    """Extract sequentially with rate limit waits. Fallback when batch API is down."""
    model = model or CLAUDE_MODEL
    client = get_client()
    chunks = _build_chunks(document_text)
    print(f"Sequential processing: {len(chunks)} chunks (~{len(chunks)} min)")

    if progress_callback:
        progress_callback(0, len(chunks))

    # The cacheable prefix is identical across chunks — render it once so every
    # sequential call reads the same cache entry (sequential calls benefit most
    # reliably from caching).
    static_text = EXTRACTION_PROMPT_STATIC.format(
        manager_context=manager_context,
        report_date_context=report_date_context,
        known_holdings=holdings_str,
    )
    all_results = []
    for i, chunk in enumerate(chunks):
        if i > 0:
            wait_secs = 65
            print(f"  Waiting {wait_secs}s for rate limit reset...")
            if progress_callback:
                progress_callback(i, len(chunks), waiting=True, wait_seconds=wait_secs)
            time.sleep(wait_secs)

        print(f"Processing chunk {i + 1}/{len(chunks)} ({len(chunk)} chars)...")
        if progress_callback:
            progress_callback(i + 1, len(chunks))

        content = cached_content_blocks(
            static_text, EXTRACTION_PROMPT_TAIL.format(document_text=chunk)
        )

        message = client.messages.create(
            model=model,
            max_tokens=16384,
            **thinking_kwargs(model),
            **temperature_kwargs(model),
            messages=[{"role": "user", "content": content}],
        )
        chunk_results = _parse_response(response_text(message))
        all_results.extend(chunk_results)

    print(f"Sequential complete: {len(all_results)} total holdings extracted")
    return all_results
