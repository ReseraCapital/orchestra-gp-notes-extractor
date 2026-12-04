"""PDFs: the local cache, what the source offers, fetching, and viewing."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel

from gp_notes.sources import list_cached_documents
from gp_notes.storage import build_mirror
from app.backend import jobs
from app.backend.deps import get_settings, get_source, safe_path

router = APIRouter()


def _safe_stem(filename: str) -> str:
    return filename.replace(" ", "_").removesuffix(".pdf").removesuffix(".PDF")


def _size(path) -> int | None:
    try:
        return path.stat().st_size
    except OSError:
        return None   # only in cloud storage so far


@router.get("")
def list_cached() -> list[dict]:
    """Downloaded PDFs (on this machine and/or in cloud storage), with whether results exist."""
    settings = get_settings()
    runs = settings.runs_dir
    out = []
    for doc in list_cached_documents(settings.pdf_dir, build_mirror(settings)):
        stem = _safe_stem(doc.filename)
        results = sorted(runs.glob(f"{stem}_????????_??????_results_consolidated.csv")) if runs.exists() else []
        out.append({
            "filename": doc.filename,
            "doc_id": doc.doc_id,
            "source": doc.source,
            "fund_name": doc.fund_name,
            "report_date": doc.report_date,
            "size_bytes": _size(settings.pdf_dir / doc.filename),
            "stored": doc.metadata.get("stored", "local"),
            "has_results": bool(results),
            "latest_result": results[-1].name if results else None,
        })
    return sorted(out, key=lambda d: d["filename"].lower())


@router.get("/source")
async def list_source(since: str | None = None, until: str | None = None) -> list[dict]:
    """Documents available from the configured source (FactSet or local folder)."""
    try:
        docs = await run_in_threadpool(get_source().list_documents, since, until)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"source error: {e}")
    cached = {d.filename for d in list_cached_documents(get_settings().pdf_dir)}
    return [{**{k: v for k, v in d.to_dict().items() if k != "metadata"},
             "cached": d.filename in cached} for d in docs]


class FetchRequest(BaseModel):
    since: str | None = None
    until: str | None = None
    doc_ids: list[str] | None = None   # None = everything in the date range
    force: bool = False


@router.post("/fetch")
def fetch(req: FetchRequest) -> dict:
    """Download documents from the source (runs as a background job)."""

    def work(job: dict) -> dict:
        source = get_source()
        docs = source.list_documents(since=req.since, until=req.until)
        if req.doc_ids is not None:
            wanted = set(req.doc_ids)
            docs = [d for d in docs if d.doc_id in wanted]
        fetched, failed = [], []
        for doc in docs:
            try:
                source.fetch(doc, force=req.force)
                fetched.append(doc.filename)
            except Exception as e:
                print(f"  FAILED {doc.filename}: {e}")
                failed.append({"filename": doc.filename, "error": str(e)})
        print(f"Fetched {len(fetched)}/{len(docs)} document(s)")
        return {"fetched": fetched, "failed": failed}

    label = f"Fetch {len(req.doc_ids)} document(s)" if req.doc_ids is not None else "Fetch from source"
    return jobs.submit("fetch", label, work)


@router.get("/file/{filename}")
def pdf_file(filename: str) -> FileResponse:
    """The PDF itself, for the in-app viewer (pulled from cloud storage if needed)."""
    settings = get_settings()
    build_mirror(settings).pull(settings.pdf_dir / filename)
    path = safe_path(settings.pdf_dir, filename)
    return FileResponse(path, media_type="application/pdf",
                        headers={"Content-Disposition": f'inline; filename="{path.name}"'})
