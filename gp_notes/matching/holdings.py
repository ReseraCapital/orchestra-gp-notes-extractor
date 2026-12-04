"""Matching of extracted holding names to reference holdings from the holdings database.

Uses a persistent mapping cache, then fuzzy matching, then falls back to
Claude API for names that don't fuzzy-match (e.g., "IVC Evidensia" →
"Independent Vetcare, Ltd.").
"""

import concurrent.futures
import json
import os
import re
import threading
from pathlib import Path

import anthropic
import pandas as pd
from rapidfuzz import fuzz

from gp_notes.config import CLAUDE_MODEL_CHEAP, MATCH_THRESHOLD, MIN_CLAUDE_MATCH_CONFIDENCE, OUTPUT_DIR
from gp_notes.llm.utils import response_text as _text_of, thinking_kwargs
from gp_notes.llm.utils import temperature_kwargs


# Hard wall-clock timeout for any single Claude match call. The Anthropic
# SDK's `timeout=60.0, max_retries=2` should normally cap a stuck request at
# ~3 minutes, but in practice we've seen it hang indefinitely under load
# (httpx connection pool / SDK retry edge cases). This wrapper enforces a
# hard ceiling and treats anything past it as no_match so the matching loop
# always makes progress.
_CLAUDE_MATCH_WALL_TIMEOUT_S = 240.0
# Shared executor so we don't churn through threads. Background threads from
# this pool are abandoned on timeout (Python can't kill threads), but they
# will eventually unblock and exit when the SDK gives up.
_match_executor = concurrent.futures.ThreadPoolExecutor(
    max_workers=20, thread_name_prefix="claude-match"
)


def _claude_match_with_timeout(
    extracted_name: str, unique_holdings: pd.DataFrame, model: str | None = None
) -> dict | None:
    """Wall-clock-bounded wrapper around _claude_match. Returns None on
    timeout, exception, or genuine no-match."""
    fut = _match_executor.submit(_claude_match, extracted_name, unique_holdings, model)
    try:
        return fut.result(timeout=_CLAUDE_MATCH_WALL_TIMEOUT_S)
    except concurrent.futures.TimeoutError:
        print(
            f"  Claude match WALL TIMEOUT for '{extracted_name}' "
            f"after {_CLAUDE_MATCH_WALL_TIMEOUT_S:.0f}s — abandoning, treating as no_match"
        )
        return None
    except Exception as e:
        print(f"  Claude match raised for '{extracted_name}': {e}")
        return None


# Common suffixes to strip for better matching
STRIP_SUFFIXES = [
    r"\bInc\.?$", r"\bLLC$", r"\bLtd\.?$", r"\bLP$", r"\bL\.P\.$",
    r"\bCorp\.?$", r"\bCo\.?$", r"\bCompany$", r"\bGroup$",
    r"\bHoldings$", r"\bPartners$", r"\bCapital$",
]

STRIP_PATTERN = re.compile("|".join(STRIP_SUFFIXES), re.IGNORECASE)

MATCH_PROMPT = """\
You are verifying whether a company name from a private equity GP report matches any known holding in our database.

The name from the report is: "{extracted_name}"

The known holdings in our database are:
{holdings_list}

IMPORTANT: You must verify these are ACTUALLY THE SAME COMPANY, not just similar-sounding names.
Valid reasons two names refer to the same company:
- Brand name vs legal entity (e.g., "Google" = "Alphabet Inc.")
- Subsidiary relationship (e.g., "Instagram" = "Meta Platforms")
- Former name / rebrand (e.g., "Facebook" = "Meta Platforms")
- Abbreviation or "doing business as" name
- With/without legal suffixes (Inc, LLC, Ltd, etc.)
- Jurisdiction-specific legal-suffix variants — treat as equivalent:
    "Inc." == "Incorporated" (US)
    "Ltd." == "Limited" == "Ltd" (UK / Commonwealth)
    "Pvt. Ltd." == "Private Limited" == "Pvt Ltd" (India)
    "LLC" == "L.L.C."
    "GmbH", "AG", "B.V.", "A/S", "S.p.A.", "S.A.", "S.A.S.", "S.E.", "SCSp",
    "C.V.", "OY", "Pty Ltd", "Sp. z o.o.", "Sdn Bhd", "K.K." are
    jurisdiction markers (Germany, Switzerland, Netherlands, Denmark,
    Italy, France, Europe, Luxembourg, Finland, Australia, Poland,
    Malaysia, Japan, etc.) — accept matches that differ ONLY by these.
  These suffixes never disambiguate companies: drop them when comparing.

NOT valid matches — these are DIFFERENT companies even if names look similar:
- "Access Information Management" != "Accela, Inc." (different businesses entirely)
- "Summit Partners" != "Summit Healthcare" (different companies)
- "Cloud Software Group (fka Citrix + TIBCO)" != "Coupa Software, Inc." (sharing
  the generic word "Software" is NOT a match — entirely different companies)
- Partial word overlap does NOT mean same company

Generic descriptor words are NOT distinguishing and must NOT drive a match on
their own. Words like "Software", "Group", "Holdings", "Capital", "Partners",
"Technologies", "Tech", "Solutions", "Systems", "Services", "Industries",
"Global", "International", "Health", "Financial", "Media", "Digital" are shared
by thousands of unrelated companies. Two names that overlap ONLY on such generic
words (and differ on the distinctive part) are DIFFERENT companies — return null.
The distinctive, non-generic part of the name (e.g. "Cloud" vs "Coupa") is what
identifies the company; if those differ, it is not a match.

Use your knowledge of real companies and private equity portfolios to verify.
If you are not confident they are the SAME entity, return null.

Output discipline: return ONLY a single line of JSON. No preamble, no code fences,
no explanation around the JSON. Your response must start with `{{` and end with `}}`.
- If CONFIRMED same company: {{"match": "exact name from the list above", "confidence": 0.0-1.0, "reasoning": "explain WHY these are the same company (e.g., subsidiary, rebrand, DBA, jurisdiction-suffix variant)"}}
- If NOT the same or uncertain: {{"match": null, "confidence": 0.0, "reasoning": "why no match or why uncertain"}}
"""

# --- Name mapping cache ---
# Path is mutable so the pipeline can point it at the configured cache
# directory (`set_mapping_path`) at the start of each run.
MAPPING_FILE = OUTPUT_DIR / "name_mapping.json"
_mapping_lock = threading.Lock()


def set_mapping_path(path):
    """Override the active name-mapping file. Pass None to reset to default."""
    global MAPPING_FILE
    MAPPING_FILE = Path(path) if path is not None else OUTPUT_DIR / "name_mapping.json"


def _load_mapping() -> dict:
    """Load the persistent name mapping (empty if missing or unreadable)."""
    if MAPPING_FILE.exists():
        try:
            return json.loads(MAPPING_FILE.read_text())
        except (json.JSONDecodeError, OSError):
            return {}
    return {}


def _save_mapping(mapping: dict):
    """Atomically save the name mapping."""
    MAPPING_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = MAPPING_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(mapping, indent=2, default=str))
    os.replace(tmp, MAPPING_FILE)


def get_mapping() -> dict:
    """Public accessor for the dashboard to read the mapping."""
    return _load_mapping()


def clear_mapping_cache():
    """Delete the name mapping cache."""
    if MAPPING_FILE.exists():
        MAPPING_FILE.unlink()
    print("Cleared name mapping cache.")


def _cache_key(extracted_name: str, asset_guid: str) -> str:
    """Build a cache key scoped to asset (same name in different funds may differ)."""
    return f"{extracted_name.strip()}||{asset_guid}"


def normalize_name(name: str | None) -> str:
    """Normalize a company name for fuzzy matching. Returns "" for
    None / NaN / non-string inputs so callers don't have to special-case
    them — holdings database rows occasionally have HOLDING=NaN
    (asset-level entries with no specific portfolio company)."""
    if name is None or not isinstance(name, str):
        return ""
    name = name.strip().lower()
    name = STRIP_PATTERN.sub("", name)
    name = re.sub(r"[,.\-/]+", " ", name)
    name = re.sub(r"\s+", " ", name).strip()
    return name


def match_holding(
    extracted_name: str,
    holdings_df: pd.DataFrame,
    asset_guid: str = "",
    threshold: int = MATCH_THRESHOLD,
    use_claude_fallback: bool = True,
    model: str | None = None,
) -> dict:
    """Match an extracted holding name to a reference holding.

    Checks the persistent mapping cache first. If a match was found before
    for this (extracted_name, asset_guid), it's reused immediately.

    Then tries fuzzy matching. If that fails and use_claude_fallback is True,
    uses Claude (`model`, None -> CLAUDE_MODEL_CHEAP).

    All successful matches are saved to the mapping cache.

    Returns:
        Dict with keys: HOLDING_GUID, HOLDING, score, match_type
        match_type: "cached", "exact", "fuzzy", "claude", or "no_match"
    """
    # Coerce nulls/non-strings (Claude can occasionally emit
    # holding_name_extracted: null) so downstream string ops don't crash.
    if extracted_name is None or not isinstance(extracted_name, str):
        extracted_name = ""

    # 1. Check cache first
    with _mapping_lock:
        mapping = _load_mapping()
    key = _cache_key(extracted_name, asset_guid)
    if key in mapping:
        cached = mapping[key]
        print(f"  Cache hit: '{extracted_name}' → '{cached['HOLDING']}' (score: {cached['score']})")
        return {
            "HOLDING_GUID": cached["HOLDING_GUID"],
            "HOLDING": cached["HOLDING"],
            "score": cached["score"],
            "match_type": "cached",
        }

    # 2. Fuzzy matching
    normalized_extracted = normalize_name(extracted_name)
    unique_holdings = holdings_df[["HOLDING_GUID", "HOLDING"]].drop_duplicates()

    best_score = 0
    best_match = None

    for _, row in unique_holdings.iterrows():
        holding_name = row["HOLDING"]
        normalized_holding = normalize_name(holding_name)
        if not normalized_holding:
            continue  # asset-level rows with no HOLDING — can't match

        if normalized_extracted == normalized_holding:
            result = {
                "HOLDING_GUID": row["HOLDING_GUID"],
                "HOLDING": row["HOLDING"],
                "score": 100,
                "match_type": "exact",
            }
            _store_mapping(mapping, key, result, extracted_name, "exact")
            return result

        score = fuzz.token_sort_ratio(normalized_extracted, normalized_holding)
        if score > best_score:
            best_score = score
            best_match = row

    if best_match is not None and best_score >= threshold:
        result = {
            "HOLDING_GUID": best_match["HOLDING_GUID"],
            "HOLDING": best_match["HOLDING"],
            "score": best_score,
            "match_type": "fuzzy",
        }
        _store_mapping(mapping, key, result, extracted_name, "fuzzy")
        return result

    # 3. Claude fallback
    if use_claude_fallback:
        claude_result = _claude_match_with_timeout(extracted_name, unique_holdings, model)
        if claude_result:
            _store_mapping(mapping, key, claude_result, extracted_name, "claude")
            return claude_result

    return {
        "HOLDING_GUID": None,
        "HOLDING": None,
        "score": best_score,
        "match_type": "no_match",
    }


def _store_mapping(mapping: dict, key: str, result: dict, extracted_name: str, method: str):
    """Store a successful match in the persistent mapping."""
    with _mapping_lock:
        # Re-read to avoid overwriting concurrent writes
        mapping = _load_mapping()
        mapping[key] = {
            "HOLDING_GUID": result["HOLDING_GUID"],
            "HOLDING": result["HOLDING"],
            "score": result["score"],
            "extracted_name": extracted_name,
            "method": method,
        }
        _save_mapping(mapping)


_SALVAGE_MATCH_RE = re.compile(r'"match"\s*:\s*(null|"((?:[^"\\]|\\.)*)")')
_SALVAGE_CONF_RE = re.compile(r'"confidence"\s*:\s*([0-9.]+)')


def _salvage_match_json(text: str) -> dict | None:
    """Recover {"match", "confidence"} from a reply whose JSON broke later on.

    Returns None when the verdict itself can't be read. A recovered match is
    still checked against the holdings list by the caller, so a garbled name
    can only miss, never mis-match.
    """
    m = _SALVAGE_MATCH_RE.search(text or "")
    if not m:
        return None
    match = None if m.group(1) == "null" else json.loads(f'"{m.group(2)}"')
    c = _SALVAGE_CONF_RE.search(text)
    return {"match": match, "confidence": float(c.group(1)) if c else 0.5,
            "reasoning": "(reasoning unparseable)"}


def _claude_match(extracted_name: str, unique_holdings: pd.DataFrame,
                  model: str | None = None) -> dict | None:
    """Use Claude to match a name using world knowledge.

    `model` (None -> CLAUDE_MODEL_CHEAP) picks the matching model per-run."""
    model = model or CLAUDE_MODEL_CHEAP
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        return None

    holdings_list = "\n".join(f"- {row['HOLDING']}" for _, row in unique_holdings.iterrows())

    prompt = MATCH_PROMPT.format(
        extracted_name=extracted_name,
        holdings_list=holdings_list,
    )

    try:
        client = anthropic.Anthropic(api_key=api_key, timeout=60.0, max_retries=2)
        message = client.messages.create(
            model=model,
            # The answer is one line, but its "reasoning" can run long — most of
            # all when explaining why nothing in a large list fits — and at 256
            # it was cut off mid-string, losing the whole verdict.
            max_tokens=1024,
            **temperature_kwargs(model),
            **thinking_kwargs(model),
            messages=[{"role": "user", "content": prompt}],
        )

        response_text = _text_of(message).strip()
        if response_text.startswith("```"):
            lines = response_text.split("\n")
            response_text = "\n".join(lines[1:-1])

        try:
            result = json.loads(response_text)
        except json.JSONDecodeError:
            # The verdict ("match", "confidence") leads the object; only the
            # free-text reasoning after it breaks the JSON (truncation, a stray
            # quote). Recover the verdict rather than discard it.
            result = _salvage_match_json(response_text)
            if result is None:
                raise

        matched_name = result.get("match")
        try:
            confidence = float(result.get("confidence", 0.5))
        except (TypeError, ValueError):
            confidence = 0.5
        if matched_name and confidence < MIN_CLAUDE_MATCH_CONFIDENCE:
            print(f"  Claude rejected '{extracted_name}' → '{matched_name}' "
                  f"(confidence {confidence} < {MIN_CLAUDE_MATCH_CONFIDENCE}): {result.get('reasoning', '')}")
            return None
        if not matched_name:
            print(f"  Claude: no match for '{extracted_name}' ({str(result.get('reasoning', ''))[:160]})")
            return None
        match_row = unique_holdings[unique_holdings["HOLDING"] == matched_name]
        if match_row.empty:
            print(f"  Claude named '{matched_name}' for '{extracted_name}', which is not in the list")
            return None
        print(f"  Claude matched '{extracted_name}' → '{matched_name}' "
              f"(confidence: {confidence}, reason: {result.get('reasoning', '')})")
        return {
            "HOLDING_GUID": match_row.iloc[0]["HOLDING_GUID"],
            "HOLDING": match_row.iloc[0]["HOLDING"],
            "score": int(confidence * 100),
            "match_type": "claude",
        }
    except Exception as e:
        print(f"  Claude matching failed for '{extracted_name}': {e}")

    return None


def match_valuation_date(
    extracted_date: str,
    known_dates: list,
) -> dict:
    """Match an extracted date to the nearest known valuation date."""
    try:
        extracted_dt = pd.to_datetime(extracted_date)
        if pd.isna(extracted_dt):
            return {"matched_date": None, "days_diff": None}
    except (ValueError, TypeError):
        return {"matched_date": None, "days_diff": None}

    known_dts = pd.to_datetime(known_dates)

    if len(known_dts) == 0:
        return {"matched_date": None, "days_diff": None}

    diffs = abs(known_dts - extracted_dt)
    min_idx = diffs.argmin()
    matched = known_dts[min_idx]
    days_diff = diffs[min_idx].days

    return {
        "matched_date": matched.strftime("%Y-%m-%d"),
        "days_diff": days_diff,
    }
