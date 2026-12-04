"""Configuration from the web app: secrets, settings.yaml, setup status, connection tests.

Secrets are write-only from the browser's point of view: GET returns whether
each one is set plus a masked preview, never the value.
"""

from __future__ import annotations

import os
import time

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from app.backend import config_store
from app.backend.deps import get_settings, is_configured, reload_all
from gp_notes import config

router = APIRouter()


class SecretsUpdate(BaseModel):
    values: dict[str, str | None]


class SettingsUpdate(BaseModel):
    settings: dict


class RawSettingsUpdate(BaseModel):
    text: str


@router.get("")
def read_config() -> dict:
    data, exists = config_store.read_settings_raw()
    return {
        "settings_path": str(config_store.settings_path()),
        "env_path": str(config_store.ENV_PATH),
        "exists": exists,
        "settings": data,
        "secrets": config_store.secrets_status(),
        "choices": {
            "models": list(config.ALLOWED_MODELS),
            "default_extraction_model": config.CLAUDE_MODEL,
            "default_matching_model": config.CLAUDE_MODEL_CHEAP,
            "tiers": list(config.ALLOWED_LLAMAPARSE_TIERS),
        },
    }


@router.put("/secrets")
def save_secrets(body: SecretsUpdate) -> dict:
    try:
        config_store.update_secrets(body.values)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    reload_all()
    return {"secrets": config_store.secrets_status()}


@router.put("/settings")
def save_settings(body: SettingsUpdate) -> dict:
    try:
        path = config_store.write_settings(body.settings)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    reload_all()
    return {"saved": str(path)}


@router.get("/settings/raw")
def read_raw() -> dict:
    return {"text": config_store.read_settings_text(), "exists": is_configured()}


@router.put("/settings/raw")
def save_raw(body: RawSettingsUpdate) -> dict:
    try:
        path = config_store.write_settings_text(body.text)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    reload_all()
    return {"saved": str(path)}


@router.get("/status")
def setup_status() -> dict:
    """First-run checklist. Cheap: only checks presence, never calls external services."""
    s = get_settings()
    secrets = {r["key"]: r["is_set"] for r in config_store.secrets_status()}
    parser = s.pipeline.parser or config.DEFAULT_PDF_PARSER
    steps = [
        {"key": "settings", "label": "Save your settings", "done": is_configured()},
        {"key": "anthropic", "label": "Add your Anthropic API key", "done": secrets["ANTHROPIC_API_KEY"]},
    ]
    if parser == "llamaparse":
        steps.append({"key": "llamaparse", "label": "Add your LlamaParse API key",
                      "done": secrets["LLAMA_CLOUD_API_KEY"]})
    if s.source.type == "factset":
        method = (s.source.factset.get("auth") or {}).get("method", "api_key")
        creds = (secrets["FACTSET_OAUTH_CONFIG"] if method == "oauth"
                 else secrets["FACTSET_USERNAME"] and secrets["FACTSET_API_KEY"])
        path = (s.source.factset.get("search") or {}).get("path", "")
        steps.append({"key": "factset", "label": "Connect FactSet",
                      "done": bool(creds) and bool(path) and "REPLACE-ME" not in path})
    else:
        steps.append({"key": "source", "label": "Choose a PDF folder",
                      "done": bool(s.source.local.get("directory"))})
    if s.holdings.type == "sql":
        steps.append({"key": "holdings", "label": "Connect your holdings database",
                      "done": secrets["HOLDINGS_DB_URL"] and bool(s.holdings.sql.get("query"))})
    else:
        steps.append({"key": "holdings", "label": "Point to your holdings file",
                      "done": bool(s.holdings.csv.get("path"))})
    return {"ready": all(st["done"] for st in steps), "steps": steps}


@router.post("/test/{target}")
async def test_connection(target: str) -> dict:
    tests = {
        "anthropic": _test_anthropic,
        "source": _test_source,
        "holdings": _test_holdings,
        "results_db": _test_results_db,
        "storage": _test_storage,
    }
    if target not in tests:
        raise HTTPException(status_code=404, detail=f"unknown test {target!r}")
    started = time.time()
    try:
        message = await run_in_threadpool(tests[target])
        ok = True
    except Exception as e:  # report any failure to the user verbatim
        message, ok = f"{type(e).__name__}: {e}", False
    return {"ok": ok, "message": message, "seconds": round(time.time() - started, 1)}


def _test_anthropic() -> str:
    import anthropic
    if not os.getenv("ANTHROPIC_API_KEY"):
        raise RuntimeError("ANTHROPIC_API_KEY is not set")
    client = anthropic.Anthropic(timeout=20.0, max_retries=0)
    models = client.models.list(limit=5)
    names = [m.id for m in models.data]
    return f"Key accepted. Models visible: {', '.join(names) or 'none listed'}"


def _test_source() -> str:
    from gp_notes.sources import build_document_source
    s = get_settings()
    src = build_document_source(s)
    if hasattr(src, "test_connection"):
        info = src.test_connection()
        return (f"FactSet responded: {info['documents_on_first_page']} document(s) on the first page"
                + (f", e.g. {', '.join(info['sample'][:3])}" if info["sample"] else ""))
    docs = src.list_documents()
    return f"Found {len(docs)} PDF(s) in {s.source.local.get('directory')}"


def _test_holdings() -> str:
    from gp_notes.holdings import build_holdings_repository
    df = build_holdings_repository(get_settings()).load()
    return (f"Loaded {len(df):,} rows: {df['ASSET_GUID'].nunique():,} funds, "
            f"{df['HOLDING_GUID'].nunique():,} holdings, valuation dates "
            f"{df['VALUATION_DATE'].min()} to {df['VALUATION_DATE'].max()}")


def _test_storage() -> str:
    from gp_notes.storage import build_store
    store = build_store(get_settings())
    if store is None:
        return "Local disk only: files stay on this machine (no cloud storage configured)"
    return store.test()


def _test_results_db() -> str:
    from sqlalchemy import create_engine, text
    db = get_settings().output.database
    if not db.url:
        raise RuntimeError("RESULTS_DB_URL is not set")
    with create_engine(db.url, pool_pre_ping=True).connect() as conn:
        conn.execute(text("SELECT 1"))
    return f"Connected. Results will go to {db.schema + '.' if db.schema else ''}{db.table}"
