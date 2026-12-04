"""A non-secret summary of the active configuration."""

from __future__ import annotations

from fastapi import APIRouter

from app.backend.deps import get_settings, is_configured
from gp_notes import config

router = APIRouter()


@router.get("")
def summary() -> dict:
    s = get_settings()
    db = s.output.database
    return {
        "configured": is_configured(),
        "client": s.client,
        "source": s.source.type,
        "holdings": s.holdings.type,
        "data_dir": str(s.data_dir),
        "output_dir": str(s.output_dir),
        "mode": s.pipeline.mode,
        "parser": s.pipeline.parser or config.DEFAULT_PDF_PARSER,
        "extraction_model": s.pipeline.extraction_model or config.CLAUDE_MODEL,
        "matching_model": s.pipeline.matching_model or config.CLAUDE_MODEL_CHEAP,
        "write_xlsx": s.output.write_xlsx,
        "storage": s.storage.type or "local",
        "database_output": {"enabled": db.enabled, "table": db.table, "schema": db.schema},
    }
