"""Results: per-PDF result files, the combined deliverable, and downloads."""

from __future__ import annotations

import json
import math
import re
from collections import defaultdict
from pathlib import Path

import pandas as pd
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app.backend.deps import get_settings, safe_path
from gp_notes.storage import build_mirror

router = APIRouter()

# {safe_pdf_name}_{YYYYMMDD}_{HHMMSS}_results[_consolidated|_run].{csv|xlsx|json}
_RESULT_RE = re.compile(r"^(?P<stem>.+)_(?P<ts>\d{8}_\d{6})_results(?P<kind>_consolidated|_run)?\.(?P<ext>csv|xlsx|json)$")
_KIND = {("", "csv"): "raw", ("_consolidated", "csv"): "consolidated",
         ("_consolidated", "xlsx"): "xlsx", ("_run", "json"): "run"}


def _clean(v):
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    return v


def _table(path: Path, limit: int | None = None) -> dict:
    df = pd.read_excel(path, dtype=str) if path.suffix == ".xlsx" else pd.read_csv(path, dtype=str)
    total = len(df)
    if limit:
        df = df.head(limit)
    rows = [{k: _clean(v) for k, v in r.items()} for r in df.to_dict(orient="records")]
    return {"path": path.name, "columns": list(df.columns), "rows": rows, "row_count": total}


@router.get("")
def list_results() -> list[dict]:
    """One entry per PDF: its latest run's files, plus how many runs exist.

    With cloud storage, results written on other machines are pulled down first.
    """
    settings = get_settings()
    runs_dir = settings.runs_dir
    build_mirror(settings).sync_down(runs_dir)
    groups: dict[str, dict[str, dict]] = defaultdict(lambda: defaultdict(dict))
    if runs_dir.exists():
        for f in runs_dir.iterdir():
            m = _RESULT_RE.match(f.name)
            kind = m and _KIND.get((m["kind"] or "", m["ext"]))
            if kind:
                groups[m["stem"]][m["ts"]][kind] = f.name
    out = []
    for stem, runs in groups.items():
        ts = max(runs)
        files = runs[ts]
        meta = {}
        if "run" in files:
            try:
                meta = json.loads((runs_dir / files["run"]).read_text())
            except (OSError, json.JSONDecodeError):
                pass
        out.append({
            "pdf": meta.get("pdf_filename") or f"{stem}.pdf",
            "safe_name": stem,
            "latest_ts": ts,
            "run_count": len(runs),
            "files": files,
            "mode": meta.get("mode"),
            "rows": meta.get("consolidated_count"),
        })
    return sorted(out, key=lambda g: g["latest_ts"], reverse=True)


@router.get("/file")
def read_file(name: str, limit: int | None = None) -> dict:
    """A result CSV/XLSX from the runs folder as JSON rows."""
    path = safe_path(get_settings().runs_dir, name)
    if path.suffix not in (".csv", ".xlsx"):
        raise HTTPException(status_code=400, detail="only .csv / .xlsx")
    return _table(path, limit)


@router.get("/run-meta")
def read_run_meta(name: str) -> dict:
    path = safe_path(get_settings().runs_dir, name)
    return json.loads(path.read_text())


@router.get("/combined")
def read_combined(limit: int | None = None) -> dict:
    settings = get_settings()
    path = settings.output_dir / "combined_results.csv"
    build_mirror(settings).pull(path)
    if not path.exists():
        return {"path": None, "columns": [], "rows": [], "row_count": 0}
    return _table(path, limit)


@router.get("/download")
def download(name: str) -> FileResponse:
    """Download a result file. `name` is relative to the output folder."""
    path = safe_path(get_settings().output_dir, name)
    return FileResponse(path, filename=path.name)
