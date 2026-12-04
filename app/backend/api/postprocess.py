"""Post-processing: combine per-PDF results into the deliverable."""

from __future__ import annotations

from pydantic import BaseModel
from fastapi import APIRouter

from app.backend import jobs
from app.backend.deps import get_settings
from gp_notes.postprocess.combine import combine_and_write

router = APIRouter()


class CombineRequest(BaseModel):
    write_database: bool = False


@router.post("/combine")
def combine(req: CombineRequest) -> dict:
    def work(job: dict) -> dict:
        return combine_and_write(get_settings(), write_database=req.write_database)

    return jobs.submit("combine", "Combine results", work)
