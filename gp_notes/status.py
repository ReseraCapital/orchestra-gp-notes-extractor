"""Pipeline status writer for the monitoring dashboard.

Stage-based: every step in the pipeline (fetch, parse, extract_commentary,
extract_tables, match_commentary, match_tables, consolidate, fundamentals,
sentiment, write) is an entry in
`state["stages"]` with explicit status (pending|running|done|error|skipped),
timing, and progress.

Use the `StatusWriter.stage()` context manager from pipeline code:

    with self.status.stage(Stage.EXTRACT_COMMENTARY) as st:
        st.update(current, total, label="chunks")
        ...
"""

import json
import os
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta
from enum import Enum
from pathlib import Path


class Stage(str, Enum):
    FETCH = "fetch"
    PARSE = "parse"
    EXTRACT_COMMENTARY = "extract_commentary"
    EXTRACT_TABLES = "extract_tables"
    MATCH_COMMENTARY = "match_commentary"
    MATCH_TABLES = "match_tables"
    CONSOLIDATE = "consolidate"
    FUNDAMENTALS = "fundamentals"
    SENTIMENT = "sentiment"
    WRITE = "write"


_STAGE_LABEL = {
    Stage.FETCH: "Fetch PDF",
    Stage.PARSE: "Parse",
    Stage.EXTRACT_COMMENTARY: "Extract Commentary",
    Stage.EXTRACT_TABLES: "Extract Tables",
    Stage.MATCH_COMMENTARY: "Match Commentary",
    Stage.MATCH_TABLES: "Match Tables",
    Stage.CONSOLIDATE: "Consolidate",
    Stage.FUNDAMENTALS: "Fundamentals",
    Stage.SENTIMENT: "Sentiment",
    Stage.WRITE: "Write Outputs",
}

# Stages that run concurrently are tagged with the same parallel_group
# (rendered as a bracket pair in the frontend stepper).
_STAGE_PARALLEL_GROUP = {
    Stage.EXTRACT_COMMENTARY: "extract",
    Stage.EXTRACT_TABLES: "extract",
    Stage.MATCH_COMMENTARY: "match",
    Stage.MATCH_TABLES: "match",
}


def _initial_stages() -> list[dict]:
    """Build the initial stages array — all pending — in display order."""
    out = []
    for s in Stage:
        out.append({
            "key": s.value,
            "label": _STAGE_LABEL[s],
            "status": "pending",
            "started_at": None,
            "finished_at": None,
            "elapsed_ms": None,
            "progress": None,
            "parallel_group": _STAGE_PARALLEL_GROUP.get(s),
            "note": None,
        })
    return out


class StatusWriter:
    """Writes pipeline progress to a JSON file for the dashboard to read."""

    def __init__(self, path: str | Path = "output/pipeline_status.json"):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        # results.ndjson sits beside status.json
        self._results_path = self.path.parent / "results.ndjson"
        self.state = {
            "status": "idle",
            "mode": None,
            "run_type": "commentary",  # "commentary" or "table_data" — read by the Logs tab
            "pdf_filename": "",
            "stages": _initial_stages(),
            "result_counts": {"commentary": 0, "table": 0},
            "recent_results": [],      # ring buffer (last 50)
            "errors": [],
            "started_at": None,
            "updated_at": None,
            "wait_until": None,
            # Batch fields
            "batch_mode": False,
            "current_pdf_index": 0,
            "total_pdfs": 0,
            "completed_pdfs": [],
            "skipped_pdfs": [],
            "failed_pdfs": [],
            "batch_total_rows": 0,
            # Per-PDF batch context
            "current_prefix": "",
            "current_holdings_count": 0,
            # Per-run model selection ({"extraction", "matching", "parser"}) so
            # the live Jobs UI can show which models a run is using.
            "models": None,
        }

    # ---------- internal helpers ----------

    def _stage_index(self, key: Stage | str) -> int:
        target = key.value if isinstance(key, Stage) else key
        for i, s in enumerate(self.state["stages"]):
            if s["key"] == target:
                return i
        raise KeyError(f"unknown stage: {target}")

    def stage_total(self, key: Stage | str) -> int:
        """The `progress.total` recorded for a stage (e.g. the chunk count an
        extraction stage was driven with), or 0 if the stage never ran / set a
        total. Safe to call after the stage completes — finish_stage snaps
        `current` to `total` but leaves `total` intact."""
        try:
            i = self._stage_index(key)
        except KeyError:
            return 0
        prog = self.state["stages"][i].get("progress") or {}
        return int(prog.get("total") or 0)

    def _write(self):
        with self._lock:
            self.state["updated_at"] = datetime.utcnow().isoformat()
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.state, indent=2, default=str))
            os.replace(tmp, self.path)

    def _append_result_line(self, item: dict, kind: str):
        line = {**item, "kind": kind}
        with self._lock:
            with self._results_path.open("a") as f:
                f.write(json.dumps(line, default=str) + "\n")

    # ---------- run lifecycle ----------

    def start_run(self, pdf_filename: str, mode: str):
        self.state["status"] = "running"
        self.state["mode"] = mode
        self.state["pdf_filename"] = pdf_filename
        self.state["stages"] = _initial_stages()
        self.state["result_counts"] = {"commentary": 0, "table": 0}
        self.state["recent_results"] = []
        if not self.state.get("batch_mode"):
            self.state["started_at"] = datetime.utcnow().isoformat()
            self.state["errors"] = []
        # Truncate the per-job results file when a new PDF starts.
        try:
            self._results_path.unlink(missing_ok=True)
        except Exception:
            pass
        self._write()

    def finish(self):
        self.state["status"] = "done"
        self.state["wait_until"] = None
        self._write()

    def set_error(self, error_msg: str):
        self.state["status"] = "error"
        self.state["errors"].append(error_msg)
        self._write()

    # ---------- stage API ----------

    def start_stage(self, key: Stage, total: int = 0, label: str = ""):
        i = self._stage_index(key)
        s = self.state["stages"][i]
        s["status"] = "running"
        s["started_at"] = datetime.utcnow().isoformat()
        s["finished_at"] = None
        s["elapsed_ms"] = None
        if total or label:
            s["progress"] = {"current": 0, "total": total, "label": label}
        s["note"] = None
        self._write()

    def update_stage(self, key: Stage, current: int, total: int | None = None,
                     label: str | None = None, note: str | None = None):
        i = self._stage_index(key)
        s = self.state["stages"][i]
        # If the stage hasn't been explicitly started, mark it running on first update
        if s["status"] == "pending":
            s["status"] = "running"
            s["started_at"] = datetime.utcnow().isoformat()
        prog = s.get("progress") or {"current": 0, "total": 0, "label": ""}
        prog["current"] = current
        if total is not None:
            prog["total"] = total
        if label is not None:
            prog["label"] = label
        s["progress"] = prog
        if note is not None:
            s["note"] = note
        self._write()

    def finish_stage(self, key: Stage):
        i = self._stage_index(key)
        s = self.state["stages"][i]
        now = datetime.utcnow()
        s["finished_at"] = now.isoformat()
        if s.get("started_at"):
            try:
                started = datetime.fromisoformat(s["started_at"])
                s["elapsed_ms"] = int((now - started).total_seconds() * 1000)
            except Exception:
                pass
        # Snap progress to completion if it had a total
        prog = s.get("progress")
        if prog and prog.get("total"):
            prog["current"] = prog["total"]
        s["status"] = "done"
        s["note"] = None
        self._write()

    def skip_stage(self, key: Stage, reason: str = ""):
        i = self._stage_index(key)
        s = self.state["stages"][i]
        s["status"] = "skipped"
        s["note"] = reason or None
        self._write()

    def fail_stage(self, key: Stage, error: str):
        i = self._stage_index(key)
        s = self.state["stages"][i]
        s["status"] = "error"
        s["note"] = error[:200] if error else None
        self._write()

    @contextmanager
    def stage(self, key: Stage, total: int = 0, label: str = ""):
        """Context manager: starts the stage on enter, finishes on success,
        marks error on exception. Yields a small handle for progress updates."""
        self.start_stage(key, total=total, label=label)
        handle = _StageHandle(self, key)
        try:
            yield handle
        except Exception as e:
            self.fail_stage(key, str(e))
            raise
        else:
            self.finish_stage(key)

    # ---------- waiting (rate limit) ----------

    def set_waiting(self, seconds: int, key: Stage | str | None = None):
        self.state["wait_until"] = (
            datetime.utcnow() + timedelta(seconds=seconds)
        ).isoformat()
        if key is not None:
            try:
                i = self._stage_index(key)
                self.state["stages"][i]["note"] = f"waiting {seconds}s for rate limit"
            except KeyError:
                pass
        self._write()

    # ---------- results ----------

    def add_result(self, item: dict, kind: str = "commentary"):
        if kind not in ("commentary", "table"):
            kind = "commentary"
        self._append_result_line(item, kind)
        self.state["result_counts"][kind] += 1
        # Keep a small ring buffer for the live tab
        rec = self.state["recent_results"]
        rec.append({**item, "kind": kind})
        if len(rec) > 50:
            del rec[: len(rec) - 50]
        self._write()

    # ---------- run type (legacy, still used by a couple of callers) ----------

    def set_run_type(self, run_type: str):
        self.state["run_type"] = run_type
        self._write()

    def set_models(self, models: dict | None):
        """Record the per-run model selection so the live Jobs UI can show it."""
        self.state["models"] = models
        self._write()

    # ---------- batch ----------

    def start_batch(self, total_pdfs: int):
        self.state["status"] = "running"
        self.state["batch_mode"] = True
        self.state["total_pdfs"] = total_pdfs
        self.state["current_pdf_index"] = 0
        self.state["completed_pdfs"] = []
        self.state["skipped_pdfs"] = []
        self.state["failed_pdfs"] = []
        self.state["batch_total_rows"] = 0
        self.state["started_at"] = datetime.utcnow().isoformat()
        self.state["errors"] = []
        self._write()

    def set_batch_pdf(self, index: int, filename: str):
        self.state["current_pdf_index"] = index
        self.state["pdf_filename"] = filename
        self.state["stages"] = _initial_stages()
        self.state["result_counts"] = {"commentary": 0, "table": 0}
        self.state["recent_results"] = []
        self._write()

    def set_batch_prefix(self, filename: str, prefix: str, holdings_count: int):
        self.state["current_prefix"] = prefix
        self.state["current_holdings_count"] = holdings_count
        self._write()

    def complete_batch_pdf(self, filename: str, row_count: int, prefix: str = ""):
        self.state["completed_pdfs"].append({
            "name": filename, "rows": row_count, "prefix": prefix,
        })
        self.state["batch_total_rows"] += row_count
        self._write()

    def skip_batch_pdf(self, filename: str, reason: str):
        self.state["skipped_pdfs"].append({"name": filename, "reason": reason})
        self._write()

    def fail_batch_pdf(self, filename: str, error: str):
        self.state["failed_pdfs"].append({"name": filename, "error": error})
        self._write()


class _StageHandle:
    """Small handle yielded by StatusWriter.stage() for progress updates."""

    __slots__ = ("_writer", "_key")

    def __init__(self, writer: StatusWriter, key: Stage):
        self._writer = writer
        self._key = key

    def update(self, current: int, total: int | None = None,
               label: str | None = None, note: str | None = None,
               waiting: bool = False, wait_seconds: int = 0):
        if waiting:
            self._writer.set_waiting(wait_seconds, key=self._key)
            return
        self._writer.update_stage(self._key, current, total=total,
                                   label=label, note=note)

    def note(self, note: str):
        self._writer.update_stage(self._key, current=
                                   (self._writer.state["stages"][
                                       self._writer._stage_index(self._key)
                                   ]["progress"] or {}).get("current", 0),
                                   note=note)
