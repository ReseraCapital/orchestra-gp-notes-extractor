"""PDFs from a local or network folder.

    source:
      type: local
      local:
        directory: /path/to/gp_letters    # scanned recursively for *.pdf

Useful for trials, for manual drops, and as a fallback when FactSet is down.
"""

from __future__ import annotations

import shutil
from datetime import date
from pathlib import Path

from gp_notes.sources.base import DocumentSource, SourceDocument


class LocalFolderSource(DocumentSource):
    name = "local"

    def __init__(self, pdf_dir: Path, directory: str | Path, mirror=None):
        super().__init__(pdf_dir, mirror)
        self.directory = Path(directory).expanduser()

    def list_documents(self, since: str | None = None, until: str | None = None) -> list[SourceDocument]:
        if not self.directory.exists():
            raise FileNotFoundError(f"source.local.directory does not exist: {self.directory}")
        docs = []
        for pdf in sorted(self.directory.rglob("*.pdf")):
            modified = date.fromtimestamp(pdf.stat().st_mtime).isoformat()
            if (since and modified < since) or (until and modified > until):
                continue
            docs.append(SourceDocument(
                doc_id=str(pdf.relative_to(self.directory)),
                filename=pdf.name,
                source=self.name,
                metadata={"path": str(pdf), "modified": modified},
            ))
        return docs

    def _download(self, doc: SourceDocument, dest: Path) -> None:
        shutil.copy2(doc.metadata["path"], dest)
