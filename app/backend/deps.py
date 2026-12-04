"""Shared, lazily-created objects: settings, document source and the pipeline.

The pipeline loads reference holdings once (on first use) and is reused by
every job, so starting a run doesn't re-query the holdings database.
"""

from __future__ import annotations

import threading
from functools import lru_cache
from pathlib import Path

from fastapi import HTTPException

from gp_notes.pipeline import Pipeline
from gp_notes.settings import Settings, load_settings
from gp_notes.sources import DocumentSource, build_document_source

_pipeline: Pipeline | None = None
_pipeline_lock = threading.Lock()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Active settings. Before first-time setup (no settings.yaml yet) the
    example template is used, so the UI can load and show the setup checklist."""
    from app.backend.config_store import EXAMPLE_SETTINGS_PATH, settings_path
    if not settings_path().exists():
        return load_settings(EXAMPLE_SETTINGS_PATH)
    return load_settings(settings_path())


def is_configured() -> bool:
    from app.backend.config_store import settings_path
    return settings_path().exists()


@lru_cache(maxsize=1)
def get_source() -> DocumentSource:
    return build_document_source(get_settings())


def get_pipeline() -> Pipeline:
    """The shared pipeline, set up (holdings loaded) on first call."""
    global _pipeline
    with _pipeline_lock:
        if _pipeline is None:
            try:
                source = get_source()
            except Exception as e:  # e.g. FactSet not configured yet: cached PDFs still run
                print(f"Document source unavailable ({e}); runs will use cached PDFs only")
                source = None
            _pipeline = Pipeline(get_settings(), source=source).setup()
        return _pipeline


def reload_all() -> None:
    """Drop cached settings, source and pipeline after the configuration changes.

    A job already running keeps the pipeline it started with; the next job
    picks up the new configuration (and reloads holdings).
    """
    global _pipeline
    with _pipeline_lock:
        get_settings.cache_clear()
        get_source.cache_clear()
        _pipeline = None


def reload_holdings() -> int:
    """Reload holdings from the database (e.g. after the client adds a fund)."""
    pipe = get_pipeline()
    with _pipeline_lock:
        pipe.setup()
    return len(pipe.all_holdings)


def safe_path(root: Path, relative: str) -> Path:
    """Resolve `relative` under `root`, refusing anything that escapes it."""
    root = root.resolve()
    path = (root / relative).resolve()
    if root != path and root not in path.parents:
        raise HTTPException(status_code=400, detail="path outside allowed folder")
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"not found: {relative}")
    return path
