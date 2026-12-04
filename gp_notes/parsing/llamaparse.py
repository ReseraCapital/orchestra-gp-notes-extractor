"""LlamaParse (agentic tier) PDF→markdown extraction.

A hosted-API alternative to Docling for parsing the GP report tables. Docling
flattens the dense Schedule-of-Investments tables and concatenates numbers from
adjacent rows/companies into one cell (e.g. Dye & Durham's Revolver landing under
Doxim); LlamaParse's agentic tier reads the column structure correctly and also
omits the diagonal recipient watermark, so no separate watermark strip is needed
on this path.

Requires LLAMA_CLOUD_API_KEY (https://cloud.llamaindex.ai). ~1.25¢/page.
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

from gp_notes.config import ALLOWED_LLAMAPARSE_TIERS, DEFAULT_LLAMAPARSE_TIER

_VERSION = "latest"


def extract_markdown(pdf_path: str | Path, tier: str | None = None) -> str:
    """Parse a PDF to markdown via LlamaParse. Pages joined with `---` separators
    and `<!-- page N -->` markers (same shape the section splitter expects).

    `tier`: "agentic" (default) or "cost_effective" (~3.3× cheaper, lower table
    fidelity). None -> config default (agentic)."""
    tier = (tier or DEFAULT_LLAMAPARSE_TIER).lower()
    if tier not in ALLOWED_LLAMAPARSE_TIERS:
        raise ValueError(
            f"Unknown LlamaParse tier '{tier}' (expected one of {ALLOWED_LLAMAPARSE_TIERS})"
        )
    load_dotenv()
    pdf_path = Path(pdf_path)
    if not pdf_path.exists():
        raise FileNotFoundError(f"PDF not found: {pdf_path}")
    api_key = os.environ.get("LLAMA_CLOUD_API_KEY")
    if not api_key:
        raise RuntimeError(
            "LLAMA_CLOUD_API_KEY not set (get one at https://cloud.llamaindex.ai). "
            "Required for the LlamaParse parser; switch parser to 'docling' to avoid it."
        )

    from llama_cloud import LlamaCloud

    client = LlamaCloud(api_key=api_key)
    file_obj = client.files.create(file=pdf_path, purpose="parse")
    result = client.parsing.parse(
        file_id=file_obj.id,
        tier=tier,
        version=_VERSION,
        output_options={"markdown": {"tables": {"output_tables_as_markdown": True}}},
        expand=["markdown"],
    )
    pages = getattr(getattr(result, "markdown", None), "pages", None) or []
    chunks = [p.markdown for p in pages if getattr(p, "markdown", None)]
    if not chunks:
        raise RuntimeError(f"LlamaParse returned no markdown for {pdf_path.name}")
    return "\n\n---\n\n".join(
        f"<!-- page {i + 1} -->\n\n{chunk}" for i, chunk in enumerate(chunks)
    )
