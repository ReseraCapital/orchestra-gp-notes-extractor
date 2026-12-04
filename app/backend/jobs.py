"""Background jobs: runs, fetches and combines, one at a time.

Each job gets a folder `<output>/jobs/<job_id>/` holding:
    job.json     job metadata (status, options, result)
    status.json  live pipeline status (StatusWriter), streamed to the UI
    log.txt      everything the job printed

Jobs execute on a single worker thread: the matcher's caches and the shared
pipeline are not safe to run concurrently, and the Anthropic Batch API already
parallelizes the heavy work.
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import threading
import traceback
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from app.backend.deps import get_settings

_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="job")
_lock = threading.Lock()
_jobs: dict[str, dict] = {}
_futures: dict[str, Future] = {}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _jobs_dir() -> Path:
    return get_settings().jobs_dir


def _save(job: dict) -> None:
    path = Path(job["dir"]) / "job.json"
    path.write_text(json.dumps(job, indent=2, default=str))


def _update(job_id: str, **fields) -> dict:
    with _lock:
        job = _jobs[job_id]
        job.update(fields)
        _save(job)
        return dict(job)


class _Tee(io.TextIOBase):
    """Write to the job log and the real console."""

    def __init__(self, log, console):
        self.log, self.console = log, console

    def write(self, s):
        self.log.write(s)
        self.log.flush()
        self.console.write(s)
        return len(s)

    def flush(self):
        self.log.flush()
        self.console.flush()


def submit(kind: str, label: str, work: Callable[[dict], dict | None], **meta) -> dict:
    """Queue `work(job)`; it receives the job dict (with status_file/log_file) and
    returns a result dict stored on the job."""
    job_id = f"{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    job_dir = _jobs_dir() / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    job = {
        "id": job_id, "kind": kind, "label": label, "status": "queued",
        "created_at": _now(), "started_at": None, "finished_at": None,
        "dir": str(job_dir),
        "status_file": str(job_dir / "status.json"),
        "log_file": str(job_dir / "log.txt"),
        "error": None, "result": None, **meta,
    }
    with _lock:
        _jobs[job_id] = job
        _save(job)
        _futures[job_id] = _executor.submit(_execute, job_id, work)
    return dict(job)


def _execute(job_id: str, work: Callable[[dict], dict | None]) -> None:
    job = _update(job_id, status="running", started_at=_now())
    with open(job["log_file"], "a", buffering=1) as log:
        # Process-wide redirect: fine because only one job runs at a time, and it
        # also captures output from the pipeline's own worker threads.
        tee = _Tee(log, sys.__stdout__)
        with contextlib.redirect_stdout(tee), contextlib.redirect_stderr(tee):
            try:
                result = work(job)
                _update(job_id, status="done", finished_at=_now(), result=result)
            except Exception as e:
                traceback.print_exc()
                _update(job_id, status="error", finished_at=_now(), error=str(e))


def get(job_id: str) -> dict | None:
    with _lock:
        job = _jobs.get(job_id)
        return dict(job) if job else _load_from_disk(job_id)


def _load_from_disk(job_id: str) -> dict | None:
    path = _jobs_dir() / job_id / "job.json"
    if not path.exists():
        return None
    job = json.loads(path.read_text())
    if job.get("status") in ("queued", "running"):
        job["status"] = "interrupted"      # the server restarted mid-job
    return job


def list_jobs(limit: int = 50) -> list[dict]:
    """Recent jobs, newest first (in-memory plus earlier ones on disk)."""
    with _lock:
        jobs = {k: dict(v) for k, v in _jobs.items()}
    root = _jobs_dir()
    if root.exists():
        for d in sorted(root.iterdir(), reverse=True)[: limit * 2]:
            if d.name not in jobs and (job := _load_from_disk(d.name)):
                jobs[d.name] = job
    return sorted(jobs.values(), key=lambda j: j["created_at"], reverse=True)[:limit]


def cancel(job_id: str) -> bool:
    """Cancel a queued job. A running job can't be interrupted safely mid-batch."""
    fut = _futures.get(job_id)
    if fut and fut.cancel():
        _update(job_id, status="cancelled", finished_at=_now())
        return True
    return False
