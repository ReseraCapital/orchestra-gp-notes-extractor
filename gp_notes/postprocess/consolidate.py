"""Consolidate multiple commentary rows into one per (ASSET_GUID, HOLDING_GUID, VALUATION_DATE).

Runs AFTER matching, so rows are grouped by their matched HOLDING_GUID.
Multiple extracted names that map to the same HOLDING_GUID get merged.
Uses Claude Haiku to merge duplicate commentaries.
Table data is concatenated as-is (no LLM processing).
"""

import json
import os

import anthropic
import pandas as pd

from gp_notes.config import CLAUDE_MODEL, CLAUDE_MODEL_CHEAP
from gp_notes.llm.utils import response_text, temperature_kwargs, thinking_kwargs


_KEY_COLS = ("ASSET_GUID", "HOLDING_GUID", "VALUATION_DATE")
_VALID_STATUSES = ("current", "fully_realized", "unknown")


def _normalize_status(s) -> str:
    if s is None:
        return "unknown"
    s = str(s).strip().lower()
    return s if s in _VALID_STATUSES else "unknown"


def _aggregate_status_votes(rows: list[dict]) -> tuple[str, str]:
    """Reconcile holding_status across multiple rows describing the same holding.

    Rules:
    - All "unknown" → "unknown"
    - One non-unknown class + unknowns → that class (positive evidence beats absence)
    - All non-unknown rows agree → that class
    - Mix of "current" AND "fully_realized" → Haiku tiebreaker (rare)

    Returns (status, reason). Reason is the strongest single citation we found
    (or the tiebreaker's rationale).
    """
    votes: list[tuple[str, str]] = []
    for r in rows:
        s = _normalize_status(r.get("HOLDING_STATUS") or r.get("holding_status"))
        reason = (r.get("HOLDING_STATUS_REASON") or r.get("holding_status_reason") or "").strip()
        votes.append((s, reason))

    non_unknown = [(s, reason) for (s, reason) in votes if s != "unknown"]
    if not non_unknown:
        unknown_reasons = [r for (_, r) in votes if r]
        return "unknown", (unknown_reasons[0] if unknown_reasons else "")

    classes = {s for (s, _) in non_unknown}
    if len(classes) == 1:
        status = next(iter(classes))
        reason = next((r for (s, r) in non_unknown if s == status and r), "")
        return status, reason

    # Disagreement: "current" AND "fully_realized" both appeared. Tiebreak.
    return _claude_status_tiebreaker(non_unknown)


def _claude_status_tiebreaker(votes: list[tuple[str, str]]) -> tuple[str, str]:
    """Reconcile contradictory holding_status votes via Claude Haiku.

    Called only when chunks disagreed (one said "current", another said
    "fully_realized"). Sees only the citations — small, cheap.
    """
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        # No API access — bias toward "current" (safer; partial-exit traps mean
        # any retention citation beats a realization citation we can't verify).
        for s, r in votes:
            if s == "current":
                return "current", r
        return votes[0]

    bullets = "\n".join(
        f"- vote: {s} — evidence: {r or '(no reason given)'}"
        for (s, r) in votes
    )
    prompt = (
        "Excerpts about ONE portfolio company in a single GP investor report were\n"
        "independently classified for `holding_status`. They disagree. Reconcile.\n\n"
        "Definitions:\n"
        '- "current" — fund still holds ANY position (includes partial exits,\n'
        "  dividend recaps, post-IPO retention, minority sales, rolled equity).\n"
        '- "fully_realized" — fund has ZERO remaining position. Requires explicit\n'
        '  evidence: "fully exited", "fully disposed of", "completed the sale of"\n'
        "  with no retention follow-up, or a dedicated Realized-only section.\n"
        '- "unknown" — no clear signal.\n\n'
        "Rules:\n"
        "1. CRITICAL — `holding_status` reflects status AS OF the report date.\n"
        '   Post-period or pending events ("Subsequent to quarter-end",\n'
        '   "Subsequent to period-end", "On [date after report period]", "has\n'
        '   entered into a definitive agreement", "pending close", "expected\n'
        '   to close") do NOT make a holding fully_realized for THIS report —\n'
        '   the position is still held as of report date → "current". The\n'
        "   exit becomes fully_realized only in the NEXT period's report.\n"
        "2. If ANY excerpt cites retention as of the report period (continues to\n"
        '   own, retains, remaining stake/shares, "while retaining"), the answer\n'
        '   is "current". Realization events alone do not override retention.\n'
        "3. Realized proceeds + retained shares = partial exit = current.\n"
        "4. If excerpts describe events at different times within the report\n"
        "   period, use the status as of the report period (most recent\n"
        "   confirmed state within the period).\n"
        '5. If after applying rules 1-4 you cannot decide, return "unknown".\n\n'
        f"Votes:\n{bullets}\n\n"
        'Output ONLY one line of JSON: {"holding_status": "...", "reason": "..."}\n'
        'where reason is one short sentence (≤ 200 chars) explaining the choice.'
    )

    try:
        client = anthropic.Anthropic(api_key=api_key, timeout=60.0, max_retries=2)
        message = client.messages.create(
            model=CLAUDE_MODEL_CHEAP,
            max_tokens=256,
            **thinking_kwargs(CLAUDE_MODEL_CHEAP),
            **temperature_kwargs(CLAUDE_MODEL_CHEAP),
            messages=[{"role": "user", "content": prompt}],
        )
        text = response_text(message).strip()
        if text.startswith("```"):
            text = "\n".join(text.split("\n")[1:-1])
        data = json.loads(text)
        status = _normalize_status(data.get("holding_status"))
        reason = (data.get("reason") or "").strip()[:200]
        return status, reason
    except Exception as e:
        print(f"  holding_status tiebreaker failed: {e}; biasing to 'current'")
        for s, r in votes:
            if s == "current":
                return "current", r
        return votes[0]


def merge_table_into_commentary(
    commentary_rows: list[dict],
    table_rows: list[dict],
) -> list[dict]:
    """Explicit OUTER join on (ASSET_GUID, HOLDING_GUID, VALUATION_DATE).

    For matched rows (rows with a non-empty HOLDING_GUID):
      - commentary rows are the primary list; each row's TABLE_DATA is
        REPLACED with the table extractor's output for the same key
      - table rows whose key has no commentary counterpart are kept as
        standalone rows so no holding gets dropped

    Unmatched rows (HOLDING_GUID is None/empty — i.e. MATCH_TYPE="no_match")
    bypass the join entirely and pass through unchanged. This is critical:
    multiple unmatched rows would otherwise share the same `(None, None, date)`
    key and incorrectly coalesce, swallowing each other's data.

    Net effect: every input row is represented in the output (true outer
    join semantics for matched rows, identity passthrough for unmatched).
    """

    def is_unmatched(r: dict) -> bool:
        return not (r.get("HOLDING_GUID"))

    def key_of(r: dict) -> tuple:
        return tuple(r.get(c) or "" for c in _KEY_COLS)

    # Partition: matched vs unmatched, on each side.
    com_matched = [r for r in commentary_rows if not is_unmatched(r)]
    com_unmatched = [r for r in commentary_rows if is_unmatched(r)]
    tab_matched = [r for r in table_rows if not is_unmatched(r)]
    tab_unmatched = [r for r in table_rows if is_unmatched(r)]

    # Index tables by key (only the matched ones — unmatched table rows
    # don't have a meaningful key to join on).
    table_by_key: dict[tuple, list[dict]] = {}
    for r in tab_matched:
        table_by_key.setdefault(key_of(r), []).append(r)

    out: list[dict] = []
    consumed_keys: set[tuple] = set()

    # Pass 1: every matched commentary row, with TABLE_DATA replaced from
    # the corresponding table rows (concatenated + deduped).
    for r in com_matched:
        k = key_of(r)
        merged = dict(r)
        rows_for_key = table_by_key.get(k)
        if rows_for_key:
            tds = [str(t.get("TABLE_DATA") or "").strip() for t in rows_for_key]
            unique_tds: list[str] = []
            seen: set[str] = set()
            for t in tds:
                if t and t not in seen:
                    seen.add(t)
                    unique_tds.append(t)
            if unique_tds:
                merged["TABLE_DATA"] = "\n\n".join(unique_tds)
            # Holding status: table side has PRIORITY over commentary side.
            # Tables encode the position-as-of-report-date (Unrealized > 0 ↔
            # still held), which is the authoritative snapshot. Commentary
            # narrative may describe pending or post-period events that
            # aren't yet reflected in the position. Only fall back to
            # commentary's status when the table side is "unknown".
            table_status, table_reason = _aggregate_status_votes(rows_for_key)
            if table_status != "unknown":
                merged["HOLDING_STATUS"] = table_status
                merged["HOLDING_STATUS_REASON"] = table_reason
            # else: keep commentary's existing HOLDING_STATUS / REASON
            consumed_keys.add(k)
        out.append(merged)

    # Pass 2: matched table rows whose key didn't appear in commentary —
    # standalone (table-only) rows.
    for k, rows_for_key in table_by_key.items():
        if k in consumed_keys:
            continue
        for r in rows_for_key:
            out.append(dict(r))

    # Pass 3: unmatched rows pass through unchanged. They don't participate
    # in the join — each one is its own distinct unmatched holding.
    for r in com_unmatched:
        out.append(dict(r))
    for r in tab_unmatched:
        out.append(dict(r))

    return out


MERGE_PROMPT = """\
You are consolidating GP (General Partner) commentary about a portfolio company.

Company: {holding_name}
Fund: {asset_name}
Valuation Date: {valuation_date}

Multiple commentary excerpts were extracted from different sections of the same
investor report for this company. Merge them into a single, coherent commentary.

Rules:
- Remove exact duplicates and near-duplicate sentences.
- Preserve ALL unique information and data points (numbers, dates, metrics).
- Maintain the factual, professional tone of the original.
- Organize logically (overview → performance → outlook).
- Do NOT add any information not present in the excerpts.
- MATCH THE SHAPE of the input. If the excerpts are paragraph prose, return
  paragraph prose. If they are bullet points, return bullet points. The job is
  faithful merging of distinct information, not stylistic transformation.

Excerpts to merge:
{commentaries}

Output discipline: return ONLY the merged commentary text. No preamble (no
"Here is the merged commentary:" or similar), no JSON wrapping, no code fences.
The first character of your response must be the first character of the merged
commentary.
"""


def consolidate_results(results_df: pd.DataFrame) -> pd.DataFrame:
    """Consolidate to one row per (ASSET_GUID, HOLDING_GUID, VALUATION_DATE).

    Groups by the matched HOLDING_GUID — so different extracted names that
    resolved to the same holding are merged together.

    Rows with HOLDING_GUID = None are kept as-is (no_match rows).

    Args:
        results_df: DataFrame with all extraction results (after matching)

    Returns:
        Consolidated DataFrame with one row per key
    """
    if results_df.empty:
        return results_df

    # Split: matched rows (have HOLDING_GUID) vs unmatched
    matched = results_df[results_df["HOLDING_GUID"].notna() & (results_df["HOLDING_GUID"] != "")].copy()
    unmatched = results_df[results_df["HOLDING_GUID"].isna() | (results_df["HOLDING_GUID"] == "")].copy()

    if matched.empty:
        print("No matched rows to consolidate")
        return results_df

    group_cols = ["ASSET_GUID", "HOLDING_GUID", "VALUATION_DATE"]
    counts = matched.groupby(group_cols).size().reset_index(name="count")
    singles = counts[counts["count"] == 1]
    multiples = counts[counts["count"] > 1]

    print(f"Consolidating: {len(singles)} unique matched rows, "
          f"{len(multiples)} groups to merge, "
          f"{len(unmatched)} unmatched rows kept as-is")

    consolidated = []

    # Keep single-row groups as-is
    for _, key_row in singles.iterrows():
        mask = (
            (matched["ASSET_GUID"] == key_row["ASSET_GUID"]) &
            (matched["HOLDING_GUID"] == key_row["HOLDING_GUID"]) &
            (matched["VALUATION_DATE"] == key_row["VALUATION_DATE"])
        )
        consolidated.append(matched[mask].iloc[0].to_dict())

    # Merge multi-row groups
    for _, key_row in multiples.iterrows():
        mask = (
            (matched["ASSET_GUID"] == key_row["ASSET_GUID"]) &
            (matched["HOLDING_GUID"] == key_row["HOLDING_GUID"]) &
            (matched["VALUATION_DATE"] == key_row["VALUATION_DATE"])
        )
        group_df = matched[mask]
        merged_row = _merge_group(group_df)
        consolidated.append(merged_row)

    # Combine consolidated + unmatched
    result_parts = []
    if consolidated:
        result_parts.append(pd.DataFrame(consolidated))
    if not unmatched.empty:
        result_parts.append(unmatched)

    result = pd.concat(result_parts, ignore_index=True) if result_parts else pd.DataFrame()

    # Defense-in-depth: strip any raw markdown tables that leaked into the
    # COMMENTARY field (commentary is prose; tables belong in TABLE_DATA). This
    # is conservative — it only removes markdown table rows, never prose.
    if "COMMENTARY" in result.columns:
        from gp_notes.postprocess.commentary_scrub import scrub_commentary
        result["COMMENTARY"] = result["COMMENTARY"].map(scrub_commentary)

    print(f"Consolidated to {len(result)} total rows")
    return result


def _merge_group(group_df: pd.DataFrame) -> dict:
    """Merge multiple rows for the same (ASSET_GUID, HOLDING_GUID, VALUATION_DATE)."""
    base = group_df.iloc[0].to_dict()

    # Collect all extracted names for reference
    all_names = group_df["HOLDING_NAME_EXTRACTED"].unique().tolist()
    base["HOLDING_NAME_EXTRACTED"] = " | ".join(str(n) for n in all_names)

    # Merge commentaries
    commentaries = [c for c in group_df["COMMENTARY"].tolist() if c and str(c).strip()]
    unique_commentaries = list(dict.fromkeys(commentaries))  # dedupe preserving order

    if len(unique_commentaries) <= 1:
        base["COMMENTARY"] = unique_commentaries[0] if unique_commentaries else ""
    else:
        merged = _claude_merge(
            commentaries=unique_commentaries,
            holding_name=base.get("HOLDING") or base.get("HOLDING_NAME_EXTRACTED", ""),
            asset_name=base.get("ASSET", ""),
            valuation_date=base.get("VALUATION_DATE", ""),
        )
        base["COMMENTARY"] = merged if merged else "\n\n---\n\n".join(unique_commentaries)

    # Concatenate table data (preserve all, no LLM)
    # Convert any non-string values (dicts, lists) to strings first
    table_parts = []
    for t in group_df["TABLE_DATA"].tolist():
        if not t or (isinstance(t, str) and t.strip() in ("", "nan")):
            continue
        table_parts.append(str(t) if not isinstance(t, str) else t)
    seen = set()
    unique_tables = []
    for t in table_parts:
        if t not in seen:
            seen.add(t)
            unique_tables.append(t)
    base["TABLE_DATA"] = "\n\n".join(unique_tables) if unique_tables else ""

    # Aggregate scores
    base["CONFIDENCE_SCORE"] = round(group_df["CONFIDENCE_SCORE"].astype(float).mean(), 2)
    base["MATCH_SCORE"] = group_df["MATCH_SCORE"].astype(float).max()

    # Reconcile holding_status across the chunks in this group
    status, reason = _aggregate_status_votes(group_df.to_dict("records"))
    base["HOLDING_STATUS"] = status
    base["HOLDING_STATUS_REASON"] = reason

    return base


def _claude_merge(
    commentaries: list[str],
    holding_name: str,
    asset_name: str,
    valuation_date: str,
) -> str | None:
    """Use Claude Haiku to merge multiple commentaries into one."""
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        return None

    numbered = "\n\n".join(
        f"--- Excerpt {i+1} ---\n{c}" for i, c in enumerate(commentaries)
    )

    prompt = MERGE_PROMPT.format(
        holding_name=holding_name,
        asset_name=asset_name,
        valuation_date=valuation_date,
        commentaries=numbered,
    )

    try:
        client = anthropic.Anthropic(api_key=api_key, timeout=120.0, max_retries=2)
        message = client.messages.create(
            model=CLAUDE_MODEL,
            max_tokens=4096,
            **thinking_kwargs(CLAUDE_MODEL),
            messages=[{"role": "user", "content": prompt}],
        )
        merged = response_text(message).strip()
        print(f"  Merged {len(commentaries)} excerpts for {holding_name} ({valuation_date})")
        return merged
    except Exception as e:
        print(f"  Claude merge failed for {holding_name}: {e}")
        return None
