"""Where GP letter PDFs come from: FactSet or a local folder."""

from gp_notes.sources.base import DocumentSource, Manifest, SourceDocument, list_cached_documents


def build_document_source(settings) -> DocumentSource:
    """Create the source configured under `source:` in settings.yaml."""
    from gp_notes.storage import build_mirror
    s = settings.source
    mirror = build_mirror(settings)
    kind = (s.type or "").lower()
    if kind == "factset":
        from gp_notes.sources.factset import FactSetSource
        return FactSetSource(settings.pdf_dir, s.factset, mirror=mirror)
    if kind == "local":
        from gp_notes.sources.local import LocalFolderSource
        return LocalFolderSource(settings.pdf_dir, s.local.get("directory", ""), mirror=mirror)
    raise ValueError(f"Unknown source.type {s.type!r} (expected 'factset' or 'local')")


__all__ = ["DocumentSource", "Manifest", "SourceDocument", "build_document_source", "list_cached_documents"]
