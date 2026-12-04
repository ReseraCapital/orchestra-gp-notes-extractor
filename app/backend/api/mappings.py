"""Mappings: the persistent name/fund match caches and a holdings preview."""

from __future__ import annotations

import json
import math

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool

from app.backend.deps import get_pipeline, get_settings, reload_holdings

router = APIRouter()


def _read_cache(name: str) -> dict:
    path = get_settings().cache_dir / name
    if not path.exists():
        return {"total": 0, "entries": []}
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return {"total": 0, "entries": []}
    return {"total": len(data), "entries": [{"key": k, "value": v} for k, v in data.items()]}


@router.get("/names")
def name_mapping() -> dict:
    """Extracted company name -> matched holding (key is "name||ASSET_GUID")."""
    return _read_cache("name_mapping.json")


@router.get("/funds")
def fund_mapping() -> dict:
    """Extracted fund name -> matched fund."""
    return _read_cache("fund_mapping.json")


@router.get("/holdings")
async def holdings(q: str | None = None, limit: int = 500) -> dict:
    """Reference holdings loaded from the holdings database (filter with `q`)."""
    try:
        df = (await run_in_threadpool(get_pipeline)).all_holdings
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"holdings error: {e}")
    total = len(df)
    if q:
        mask = (df["ASSET"].fillna("").str.contains(q, case=False, regex=False)
                | df["HOLDING"].fillna("").str.contains(q, case=False, regex=False))
        df = df[mask]
    rows = [{k: (None if isinstance(v, float) and math.isnan(v) else v) for k, v in r.items()}
            for r in df.head(limit).to_dict(orient="records")]
    return {"columns": list(df.columns), "rows": rows, "row_count": len(df), "total": total}


@router.post("/holdings/reload")
async def holdings_reload() -> dict:
    """Re-query the holdings database (e.g. after funds were added)."""
    try:
        return {"rows": await run_in_threadpool(reload_holdings)}
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"holdings error: {e}")
