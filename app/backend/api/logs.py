"""Run logs: one entry per processed document."""

from __future__ import annotations

from fastapi import APIRouter

from app.backend.deps import get_settings
from gp_notes.output.run_log import list_run_logs

router = APIRouter()


@router.get("")
def logs(limit: int = 200) -> list[dict]:
    return list_run_logs(get_settings().log_dir)[:limit]
