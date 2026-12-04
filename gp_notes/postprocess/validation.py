"""Pre-publish validation gate for extraction outputs.

Applies typed, deterministic checks per output schema and stamps a
``VALIDATION_STATUS`` column on every row ("ok" or a semicolon-joined list of
failed check names). Also returns a summary dict the caller can surface in a job
result and use to gate a database write.

Schema:
  - "holding_level"  : per-PDF consolidated results and combined_results.csv

All checks are additive: they read existing columns and write ONE new column
(VALIDATION_STATUS). A column that isn't present is simply not checked, so the
gate is safe to run on any variant of a schema.

Design notes:
  - Ranges use inclusive bounds. A blank/non-numeric cell is NOT a failure — we
    only flag values we can parse that fall outside the plausible band. This
    keeps the gate from drowning in noise on sparse columns.
  - Reuses ``gp_notes.extraction.invariants.parse_number`` for numeric parsing so
    $/commas/parens/%/x are handled identically to the rest of the pipeline.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from gp_notes.extraction.invariants import parse_number

# ── Thresholds (chosen to flag genuine errors, not normal data) ──────────────
# MOIC: a multiple. 0..100x covers everything real; a 500x is a units/parse bug.
MOIC_MIN, MOIC_MAX = 0.0, 100.0
# IRR quoted as PERCENT. Deep-loss deals reach ~-100%; blow-ups/early marks can
# print very large positive IRRs, so the ceiling is generous (500%).
IRR_MIN, IRR_MAX = -100.0, 500.0
# Ownership / weight percentages.
PCT_MIN, PCT_MAX = 0.0, 100.0
# Money plausibility ceiling on the SCALED (×multiplier) magnitude. $1T is far
# above any single GP-report line; exceeding it means a scale/parse error.
MONEY_CEILING = 1e12
# Dates must be real report periods.
DATE_MIN_YEAR, DATE_MAX_YEAR = 2000, 2035

VALID_MULTIPLIERS = {1, 1_000, 1_000_000}

# Known enum value sets (lowercased for comparison).
_MATCH_TYPE_OK = {"matched", "no_match"}
_HOLDING_MATCH_TYPE_OK = {"cached", "exact", "fuzzy", "claude", "no_match", "generated"}

_BLANK = {"", "nan", "none", "null"}

def _is_blank(v: Any) -> bool:
    return v is None or (isinstance(v, float) and pd.isna(v)) or str(v).strip().lower() in _BLANK


def _num(v: Any) -> "float | None":
    return parse_number(v)


def _year_ok(v: Any) -> "bool | None":
    """None when blank/unparseable-as-date (not a failure); True/False otherwise."""
    if _is_blank(v):
        return None
    try:
        ts = pd.to_datetime(str(v), errors="coerce")
    except Exception:
        return None
    if ts is None or pd.isna(ts):
        return None
    return DATE_MIN_YEAR <= ts.year <= DATE_MAX_YEAR


def _range_check(row: pd.Series, col: str, lo: float, hi: float, name: str,
                 fails: list[str]) -> None:
    if col not in row.index:
        return
    n = _num(row[col])
    if n is not None and not (lo <= n <= hi):
        fails.append(name)


def _money_check(row: pd.Series, cols: tuple[str, ...], multiplier_col: str,
                 fails: list[str]) -> None:
    mult = _num(row[multiplier_col]) if multiplier_col in row.index else None
    mult = mult if mult in VALID_MULTIPLIERS else 1
    for c in cols:
        if c not in row.index:
            continue
        n = _num(row[c])
        if n is not None and abs(n * mult) >= MONEY_CEILING:
            fails.append(f"{c}_implausible")


def _enum_check(row: pd.Series, col: str, ok: set[str], name: str,
                fails: list[str]) -> None:
    if col not in row.index:
        return
    v = row[col]
    if _is_blank(v):
        return
    if str(v).strip().lower() not in ok:
        fails.append(name)


# Holding-level display schema uses renamed columns; money is not scaled there.
_HOLDING_MONEY = ("REALIZED_PROCEEDS",)


def _validate_holding_level(row: pd.Series) -> list[str]:
    fails: list[str] = []
    # GROSS_MOI / GROSS_IRR are text-typed in this schema but numeric when present.
    _range_check(row, "GROSS_MOI", MOIC_MIN, MOIC_MAX, "GROSS_MOI_range", fails)
    _range_check(row, "GROSS_IRR", IRR_MIN, IRR_MAX, "GROSS_IRR_range", fails)
    _money_check(row, _HOLDING_MONEY, "UNIT_MULTIPLIER", fails)  # no multiplier col → treated as 1
    if _year_ok(row.get("GP Letter Date")) is False:
        fails.append("GP_Letter_Date_range")
    # In the consolidated holding-level output, MATCH_TYPE carries the HOLDING
    # match result (cached/exact/fuzzy/claude/no_match), not the fund vocabulary.
    _enum_check(row, "MATCH_TYPE", _HOLDING_MATCH_TYPE_OK, "MATCH_TYPE_enum", fails)
    return fails


_VALIDATORS = {
    "holding_level": _validate_holding_level,
}


def validate_dataframe(df: pd.DataFrame, schema_name: str) -> tuple[pd.DataFrame, dict]:
    """Validate `df` against `schema_name`'s typed checks.

    Returns `(df_with_flags, summary)`:
      - df_with_flags: a copy with a VALIDATION_STATUS column ("ok" or a
        semicolon-joined list of failed check names).
      - summary: {"schema": name, "rows": int, "flagged": int,
                  "by_check": {check_name: count, ...}}.

    Unknown schema → no-op ("ok" everywhere) so callers never crash on a variant.
    """
    out = df.copy()
    validator = _VALIDATORS.get(schema_name)
    if out.empty or validator is None:
        out["VALIDATION_STATUS"] = "ok" if not out.empty else pd.Series(dtype=str)
        return out, {"schema": schema_name, "rows": len(out), "flagged": 0, "by_check": {}}

    statuses: list[str] = []
    by_check: dict[str, int] = {}
    flagged = 0
    for _, row in out.iterrows():
        fails = validator(row)
        if fails:
            flagged += 1
            for f in fails:
                by_check[f] = by_check.get(f, 0) + 1
            statuses.append(";".join(fails))
        else:
            statuses.append("ok")
    out["VALIDATION_STATUS"] = statuses
    summary = {
        "schema": schema_name,
        "rows": len(out),
        "flagged": flagged,
        "by_check": dict(sorted(by_check.items(), key=lambda kv: -kv[1])),
    }
    return out, summary
