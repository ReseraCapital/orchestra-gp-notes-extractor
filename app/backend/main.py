"""FastAPI entry point.

    uvicorn app.backend.main:app --port 8765      (or: gp-notes serve)

Serves the JSON API under /api and, when `app/frontend/dist` exists (after
`npm run build`), the web UI itself at /.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.backend.api import config as config_api
from app.backend.api import logs, mappings, pdfs, postprocess, results, runs, settings, stream
from app.backend.deps import get_settings

@asynccontextmanager
async def lifespan(_app: FastAPI):
    s = get_settings()   # fail fast on a bad settings file (example template before setup)
    for d in (s.pdf_dir, s.runs_dir, s.cache_dir, s.log_dir, s.jobs_dir):
        d.mkdir(parents=True, exist_ok=True)
    yield


# API reference at /api/docs: /docs belongs to the web app's Documentation page.
app = FastAPI(title="GP Notes Extractor", version="1.0.0", lifespan=lifespan,
              docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5180", "http://127.0.0.1:5180"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/healthz")
def healthz() -> dict:
    return {"ok": True}


app.include_router(settings.router, prefix="/api/settings", tags=["settings"])
app.include_router(config_api.router, prefix="/api/config", tags=["config"])
app.include_router(pdfs.router, prefix="/api/pdfs", tags=["pdfs"])
app.include_router(runs.router, prefix="/api/runs", tags=["runs"])
app.include_router(stream.router, prefix="/api/stream", tags=["stream"])
app.include_router(results.router, prefix="/api/results", tags=["results"])
app.include_router(postprocess.router, prefix="/api/postprocess", tags=["postprocess"])
app.include_router(mappings.router, prefix="/api/mappings", tags=["mappings"])
app.include_router(logs.router, prefix="/api/logs", tags=["logs"])

# Built frontend (single-page app): static assets plus index.html for any other path.
_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if _DIST.exists():
    app.mount("/assets", StaticFiles(directory=_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        candidate = (_DIST / path).resolve()
        if path and _DIST in candidate.parents and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(_DIST / "index.html")
