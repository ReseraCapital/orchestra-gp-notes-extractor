"""Combine per-document results into one deliverable.

    combined = combine_results(settings.runs_dir)

Steps:
  1. Read every `*_results_consolidated.csv` in the runs folder (display or
     internal column names both work).
  2. Keep only the newest run of each PDF, so re-running a PDF replaces its
     earlier rows (unmatched rows are kept, never collapsed on blank GUIDs).
  3. Cross-PDF merge: one holding-quarter reported in several PDFs (e.g. a
     portfolio summary and a quarterly report) collapses to one row.
  4. Apply the display schema and stamp VALIDATION_STATUS on each row.

Rows with no matched holding (blank GUIDs) are never merged with each other.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from gp_notes.output.formatting import format_for_output, parse_from_output
from gp_notes.postprocess.validation import validate_dataframe

MERGE_KEYS = ["ASSET_GUID", "HOLDING_GUID", "VALUATION_DATE"]


def _blankish(series: pd.Series) -> pd.Series:
    return series.isna() | series.astype(str).str.strip().str.lower().isin(["", "nan", "none"])


def _is_blank(v) -> bool:
    if v is None:
        return True
    try:
        if pd.isna(v):
            return True
    except (TypeError, ValueError):
        pass
    return str(v).strip().lower() in ("", "nan", "none")


def merge_cross_pdf_holdings(df: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """Collapse rows sharing (ASSET_GUID, HOLDING_GUID, VALUATION_DATE) across PDFs.

    Per merged group:
      SENTIMENT        the score furthest from 3 (ties -> the lower score);
                       SENTIMENT_REASON travels with it.
      COMMENTARY       distinct commentaries joined by a blank line.
      PDF_FILENAME     distinct filenames joined with " | ".
      everything else  the sentiment-winner's value, else the first non-blank.

    Expects internal column names. Returns (merged_df, groups_collapsed).
    """
    if not all(k in df.columns for k in MERGE_KEYS):
        return df, 0
    cols = list(df.columns)
    eligible = ~pd.concat([_blankish(df[k]) for k in MERGE_KEYS], axis=1).any(axis=1)
    passthrough, elig = df[~eligible], df[eligible]
    if elig.empty:
        return df, 0

    size = elig.groupby(MERGE_KEYS, dropna=False)[MERGE_KEYS[0]].transform("size")
    parts = [p for p in (passthrough, elig[size == 1]) if not p.empty]

    def sentiment_winner(sub: pd.DataFrame):
        scored = []
        for idx in sub.index:
            s = sub.at[idx, "SENTIMENT"] if "SENTIMENT" in sub.columns else None
            try:
                if not _is_blank(s):
                    scored.append((idx, float(s)))
            except (TypeError, ValueError):
                continue
        return max(scored, key=lambda t: (abs(t[1] - 3.0), -t[1]))[0] if scored else sub.index[0]

    def distinct(values, sep):
        seen: list[str] = []
        for v in values:
            if not _is_blank(v) and str(v).strip() not in seen:
                seen.append(str(v).strip())
        return sep.join(seen)

    collapsed = 0
    for _, sub in elig[size > 1].groupby(MERGE_KEYS, sort=False, dropna=False):
        collapsed += 1
        win = sentiment_winner(sub)
        rec = {}
        for c in cols:
            if c in ("SENTIMENT", "SENTIMENT_REASON") or c in MERGE_KEYS:
                rec[c] = sub.at[win, c]
            elif c == "COMMENTARY":
                rec[c] = distinct(sub[c].tolist(), "\n\n")
            elif c == "PDF_FILENAME":
                rec[c] = distinct(sub[c].tolist(), " | ")
            else:
                val = sub.at[win, c]
                if _is_blank(val):
                    val = next((v for v in sub[c].tolist() if not _is_blank(v)), val)
                rec[c] = val
        parts.append(pd.DataFrame([rec], columns=cols))

    merged = pd.concat(parts, ignore_index=True) if parts else df.iloc[0:0].copy()
    return merged[cols], collapsed


def combine_results(runs_dir: Path) -> tuple[pd.DataFrame, dict]:
    """Combine every consolidated per-PDF CSV in `runs_dir`. Returns (display_df, stats)."""
    csvs = sorted(Path(runs_dir).glob("*_results_consolidated.csv"))
    print(f"Found {len(csvs)} consolidated result file(s) in {runs_dir}")
    frames = []
    # File names end in a UTC timestamp, so sorted order is oldest -> newest.
    for run_no, path in enumerate(csvs):
        try:
            df = pd.read_csv(path)
        except Exception as e:
            print(f"  WARNING: could not read {path.name}: {e}")
            continue
        if not df.empty:
            frames.append(parse_from_output(df).assign(_RUN=run_no))
    if not frames:
        return pd.DataFrame(), {"inputs": len(csvs), "rows": 0}

    combined = pd.concat(frames, ignore_index=True)
    rows_in = len(combined)
    if "PDF_FILENAME" in combined.columns:
        newest = combined.groupby("PDF_FILENAME")["_RUN"].transform("max")
        combined = combined[combined["_RUN"] == newest]
    combined = combined.drop(columns="_RUN").reset_index(drop=True)
    deduped = len(combined)
    combined, collapsed = merge_cross_pdf_holdings(combined)

    display, validation = validate_dataframe(format_for_output(combined), "holding_level")
    stats = {
        "inputs": len(csvs),
        "rows_in": rows_in,
        "rows_after_dedupe": deduped,
        "cross_pdf_groups_merged": collapsed,
        "rows": len(display),
        "validation": validation,
    }
    print(f"Combined {rows_in} -> {deduped} (latest run per PDF) -> {len(display)} rows "
          f"({collapsed} cross-PDF group(s) merged); "
          f"{validation.get('flagged', 0)} row(s) flagged by validation")
    return display, stats


def combine_and_write(settings, write_database: bool = False) -> dict:
    """Combine, then write combined_results.csv/.xlsx (+ optional DB table).

    With cloud storage configured, per-document results stored there by other
    machines are pulled down first, and the combined files are uploaded after.
    Used by both `gp-notes combine` and the web app.
    """
    from gp_notes.output.writers import write_csv, write_database as write_db, write_xlsx
    from gp_notes.storage import build_mirror

    mirror = build_mirror(settings)
    pulled = mirror.sync_down(settings.runs_dir, "_results_consolidated.csv")
    if pulled:
        print(f"Pulled {pulled} result file(s) from {mirror.describe()}")

    df, stats = combine_results(settings.runs_dir)
    if df.empty:
        print("No results to combine.")
        return {**stats, "output": None}

    out = write_csv(df, settings.output_dir / "combined_results.csv")
    xlsx = write_xlsx(df, out.with_suffix(".xlsx")) if settings.output.write_xlsx else None
    db_rows = write_db(df, settings.output.database) if write_database else 0
    for f in (out, xlsx):
        if f:
            mirror.push(f)
    print(f"Wrote {out} ({len(df)} rows)")
    return {**stats, "output": out.name, "xlsx": xlsx.name if xlsx else None, "database_rows": db_rows}
