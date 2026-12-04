"""The document-source contract: where GP letter PDFs come from.

A `DocumentSource` does two things:

  1. `list_documents()` returns metadata for the PDFs available upstream.
  2. `fetch(doc)` downloads one PDF into the local cache and returns its path.

Every fetched document is recorded in `<data_dir>/pdfs/manifest.json`, so a
later `gp-notes run` keeps the upstream metadata (fund name, report date)
without calling the source again.
"""

from __future__ import annotations

import json
import re
import threading
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from pathlib import Path


@dataclass
class SourceDocument:
    """One GP letter / investor report.

    Only `doc_id` and `filename` are required. The optional hints, when the
    source provides them, make fund scoping and dating more reliable:

      fund_name    fund the document is about ("Example Partners IV, L.P.")
      manager      GP / manager name ("Example Partners")
      report_date  period the report covers, YYYY-MM-DD
      asset_guids  ASSET_GUIDs from your holdings database, if already known
    """
    doc_id: str
    filename: str
    title: str | None = None
    fund_name: str | None = None
    manager: str | None = None
    report_date: str | None = None
    asset_guids: list[str] = field(default_factory=list)
    source: str = "local"
    metadata: dict = field(default_factory=dict)
    local_path: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "SourceDocument":
        known = {k: data[k] for k in cls.__dataclass_fields__ if k in data}
        return cls(**known)


_UNSAFE = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')


def safe_filename(name: str, fallback: str) -> str:
    """A filesystem-safe PDF filename (keeps spaces, strips path separators)."""
    name = _UNSAFE.sub("_", (name or "").strip()).strip(". ") or fallback
    return name if name.lower().endswith(".pdf") else f"{name}.pdf"


class Manifest:
    """JSON index of fetched documents, keyed by filename.

    Mirrored to cloud storage when that is configured, so another machine
    sees the same source metadata (fund name, report date).
    """

    def __init__(self, path: Path, mirror=None):
        self.path = Path(path)
        self.mirror = mirror
        self._lock = threading.Lock()

    def load(self) -> dict[str, SourceDocument]:
        if not self.path.exists() and self.mirror is not None:
            self.mirror.pull(self.path)
        if not self.path.exists():
            return {}
        try:
            raw = json.loads(self.path.read_text())
        except (OSError, json.JSONDecodeError):
            return {}
        return {k: SourceDocument.from_dict(v) for k, v in raw.items()}

    def upsert(self, doc: SourceDocument) -> None:
        with self._lock:
            docs = self.load()
            docs[doc.filename] = doc
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({k: v.to_dict() for k, v in docs.items()}, indent=2, default=str))
            tmp.replace(self.path)
        if self.mirror is not None:
            self.mirror.push(self.path)

    def get(self, filename: str) -> SourceDocument | None:
        return self.load().get(filename)


class DocumentSource(ABC):
    """Base class for PDF sources. Subclass it to add a new provider."""

    name = "base"

    def __init__(self, pdf_dir: Path, mirror=None):
        from gp_notes.storage import LocalOnly
        self.pdf_dir = Path(pdf_dir)
        self.pdf_dir.mkdir(parents=True, exist_ok=True)
        self.mirror = mirror or LocalOnly()
        self.manifest = Manifest(self.pdf_dir / "manifest.json", self.mirror)

    @abstractmethod
    def list_documents(self, since: str | None = None, until: str | None = None) -> list[SourceDocument]:
        """Metadata for available documents, optionally limited to a date range (YYYY-MM-DD)."""

    @abstractmethod
    def _download(self, doc: SourceDocument, dest: Path) -> None:
        """Write the PDF bytes for `doc` to `dest`."""

    def fetch(self, doc: SourceDocument, force: bool = False) -> Path:
        """Make `doc` available locally.

        Order: local cache, then cloud storage (if configured), then the source
        itself. A freshly downloaded PDF is uploaded to cloud storage.
        """
        dest = self.pdf_dir / doc.filename
        if force or not (dest.exists() or self.mirror.pull(dest)):
            tmp = dest.with_suffix(".part")
            self._download(doc, tmp)
            tmp.replace(dest)
            print(f"  Fetched {doc.filename} ({dest.stat().st_size:,} bytes)")
            self.mirror.push(dest)
        doc.local_path = str(dest)
        self.manifest.upsert(doc)
        return dest

    def cached_documents(self) -> list[SourceDocument]:
        """Documents already downloaded (locally or in cloud storage)."""
        return list_cached_documents(self.pdf_dir, self.mirror)


def list_cached_documents(pdf_dir: Path, mirror=None) -> list[SourceDocument]:
    """Downloaded PDFs, with source metadata from the manifest.

    Includes PDFs that exist only in cloud storage (they are pulled down when a
    run needs them); `metadata["stored"]` is "local", "cloud" or "both". Needs
    no source connection, so downloaded PDFs stay usable even when the source
    (e.g. FactSet) is unreachable or not configured.
    """
    pdf_dir = Path(pdf_dir)
    docs = Manifest(pdf_dir / "manifest.json", mirror).load()
    local = {p.name: p for p in sorted(pdf_dir.glob("*.pdf"))} if pdf_dir.exists() else {}
    remote = {p.name: p for p in mirror.remote_files(pdf_dir, ".pdf")} if mirror is not None else {}

    out = []
    for name in sorted(set(local) | set(remote)):
        doc = docs.get(name) or SourceDocument(doc_id=Path(name).stem, filename=name, source="local")
        doc.local_path = str(local.get(name) or remote[name])
        doc.metadata = {**(doc.metadata or {}),
                        "stored": "both" if name in local and name in remote
                        else "local" if name in local else "cloud"}
        out.append(doc)
    return out
