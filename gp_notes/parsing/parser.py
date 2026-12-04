"""PDF parsing — pluggable backend (LlamaParse hosted API or local Docling)."""

import tempfile
from pathlib import Path

from gp_notes.config import DEFAULT_LLAMAPARSE_TIER, DEFAULT_PDF_PARSER


def create_converter():
    """Create a Docling DocumentConverter with default settings."""
    from docling.document_converter import DocumentConverter
    return DocumentConverter()


def _resolve_parser(parser: str | None) -> str:
    p = (parser or DEFAULT_PDF_PARSER or "llamaparse").lower()
    if p not in ("llamaparse", "docling"):
        raise ValueError(f"Unknown parser '{parser}' (expected 'llamaparse' or 'docling')")
    return p


def _cache_path(pdf_path: Path, parser: str, tier: str | None = None) -> Path:
    """Per-parser (and per-LlamaParse-tier) markdown cache path so outputs never
    collide. Docling keeps the legacy `<pdf>.md`. LlamaParse agentic keeps the
    legacy `<pdf>.llamaparse.md` (back-compat with existing caches); any other
    tier gets `<pdf>.llamaparse.<tier>.md` so a cost_effective parse is never
    served from an agentic cache (or vice versa)."""
    if parser == "docling":
        return pdf_path.with_suffix(".md")
    tier = (tier or DEFAULT_LLAMAPARSE_TIER).lower()
    if tier == "agentic":
        return pdf_path.with_suffix(".llamaparse.md")
    return pdf_path.with_suffix(f".llamaparse.{tier}.md")


def _parse_docling(pdf_path: Path) -> str:
    """Run Docling, stripping the diagonal watermark overlay first (left in place,
    Docling splices its glyphs into table cells). No-op for un-watermarked PDFs."""
    from gp_notes.parsing.watermark import strip_watermark
    source = pdf_path
    tmp_clean: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
            tmp_clean = Path(tf.name)
        n_forms = strip_watermark(pdf_path, tmp_clean)
        if n_forms:
            source = tmp_clean
            print(f"Stripped {n_forms} watermark form(s) from {pdf_path.name} before parsing")
        result = create_converter().convert(str(source))
        return result.document.export_to_markdown()
    finally:
        if tmp_clean is not None and tmp_clean.exists():
            tmp_clean.unlink()


def parse_pdf(pdf_path: str | Path, parser: str | None = None, tier: str | None = None,
              mirror=None) -> str:
    """Parse a PDF to markdown using the selected backend (default from config).

    `parser`: "llamaparse" (hosted) or "docling" (local). `tier` (LlamaParse
    only): "agentic" (best table fidelity) or "cost_effective" (~3.3× cheaper);
    ignored for Docling. The markdown is cached beside the PDF per parser+tier
    (and in cloud storage when `mirror` is given), so re-running a document
    never pays for a second parse, even on another machine. LlamaParse ignores
    the watermark; Docling gets a watermark-strip pass first.
    """
    pdf_path = Path(pdf_path)
    parser = _resolve_parser(parser)
    cache = _cache_path(pdf_path, parser, tier)
    if not pdf_path.exists() and not cache.exists() and not (mirror is not None and mirror.pull(pdf_path)):
        raise FileNotFoundError(f"PDF not found: {pdf_path}")
    label = parser if parser == "docling" else f"{parser}/{(tier or DEFAULT_LLAMAPARSE_TIER)}"

    if cache.exists() or (mirror is not None and mirror.pull(cache)):
        markdown = cache.read_text()
        print(f"Loaded cached {label} output: {cache.name} ({len(markdown)} chars)")
        return markdown

    if parser == "llamaparse":
        from gp_notes.parsing.llamaparse import extract_markdown
        markdown = extract_markdown(pdf_path, tier=tier)
    else:
        markdown = _parse_docling(pdf_path)

    cache.write_text(markdown)
    print(f"Parsed PDF ({label}): {pdf_path.name} ({len(markdown)} chars) — cached to {cache.name}")
    if mirror is not None:
        mirror.push(cache)
    return markdown

