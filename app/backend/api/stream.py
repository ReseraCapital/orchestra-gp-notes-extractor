"""Server-sent events: live job status + log lines, and the jobs list."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from fastapi import APIRouter, HTTPException
from sse_starlette.sse import EventSourceResponse

from app.backend import jobs
from app.backend.streaming import merged_stream

router = APIRouter()
_TERMINAL = ("done", "error", "cancelled", "interrupted")


@router.get("/job/{job_id}")
async def stream_job(job_id: str):
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")

    async def events():
        yield {"event": "job", "data": json.dumps(job, default=str)}
        async for ev in merged_stream(Path(job["status_file"]), Path(job["log_file"])):
            yield ev
            current = jobs.get(job_id)
            if current and current["status"] in _TERMINAL:
                await asyncio.sleep(1.0)   # let the final status/log lines flush
                yield {"event": "job", "data": json.dumps(current, default=str)}
                return

    return EventSourceResponse(events())


@router.get("/jobs")
async def stream_jobs():
    async def events():
        last = None
        while True:
            payload = json.dumps(jobs.list_jobs(50), default=str)
            if payload != last:
                yield {"event": "jobs", "data": payload}
                last = payload
            await asyncio.sleep(2.0)

    return EventSourceResponse(events())
