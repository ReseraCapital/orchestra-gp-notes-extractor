"""Runs: start the extraction pipeline on cached PDFs, list and cancel jobs."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.backend import jobs
from app.backend.deps import get_pipeline, get_settings
from gp_notes import config
from gp_notes.pipeline import MODES, RunOptions
from gp_notes.sources import list_cached_documents
from gp_notes.storage import build_mirror
from gp_notes.status import StatusWriter

router = APIRouter()


@router.get("/options")
def options() -> dict:
    """Choices for the run form, with the configured defaults."""
    p = get_settings().pipeline
    return {
        "modes": list(MODES),
        "parsers": ["llamaparse", "docling"],
        "tiers": list(config.ALLOWED_LLAMAPARSE_TIERS),
        "models": list(config.ALLOWED_MODELS),
        "defaults": {
            "mode": p.mode,
            "parser": p.parser or config.DEFAULT_PDF_PARSER,
            "tier": p.llamaparse_tier or config.DEFAULT_LLAMAPARSE_TIER,
            "extraction_model": p.extraction_model or config.CLAUDE_MODEL,
            "matching_model": p.matching_model or config.CLAUDE_MODEL_CHEAP,
            "write_database": get_settings().output.database.enabled,
        },
    }


class RunRequest(BaseModel):
    filenames: list[str] = []
    all: bool = False
    mode: str | None = None
    parser: str | None = None
    tier: str | None = None
    extraction_model: str | None = None
    matching_model: str | None = None
    write_database: bool | None = None


@router.post("")
def start_run(req: RunRequest) -> dict:
    settings = get_settings()
    cached = {d.filename: d for d in list_cached_documents(settings.pdf_dir, build_mirror(settings))}
    names = list(cached) if req.all else req.filenames
    missing = [n for n in names if n not in cached]
    if missing:
        raise HTTPException(status_code=404, detail=f"not in the local cache: {missing}")
    if not names:
        raise HTTPException(status_code=400, detail="no PDFs selected")
    if req.mode and req.mode not in MODES:
        raise HTTPException(status_code=400, detail=f"mode must be one of {MODES}")
    for m in (req.extraction_model, req.matching_model):
        if m and m not in config.ALLOWED_MODELS:
            raise HTTPException(status_code=400, detail=f"model {m!r} not allowed")

    opts = RunOptions(mode=req.mode, parser=req.parser, llamaparse_tier=req.tier,
                      extraction_model=req.extraction_model, matching_model=req.matching_model,
                      write_database=req.write_database)
    docs = [cached[n] for n in names]

    def work(job: dict) -> dict:
        pipe = get_pipeline()
        pipe.status = StatusWriter(job["status_file"])
        results = pipe.run_batch(docs, opts)
        return {"documents": [{"filename": r.filename, "status": r.status, "rows": r.rows,
                               "message": r.message, "outputs": r.outputs} for r in results]}

    label = names[0] if len(names) == 1 else f"{len(names)} PDFs"
    return jobs.submit("run", label, work, filenames=names, mode=req.mode or get_settings().pipeline.mode)


@router.get("")
def list_runs(limit: int = 50) -> list[dict]:
    return jobs.list_jobs(limit)


@router.get("/{job_id}")
def get_run(job_id: str) -> dict:
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    return job


@router.post("/{job_id}/cancel")
def cancel_run(job_id: str) -> dict:
    return {"cancelled": jobs.cancel(job_id)}
