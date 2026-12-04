"""Section router: keep LP-statement sections out of commentary/table extraction.

Splits a parsed-markdown document into heading-delimited sections, then uses
cheap Claude calls to label each section:

  commentary    -> portfolio-company narrative / market commentary / fund strategy
  client_level  -> LP capital-account statements, fund financial statements,
                   cash-flow statements, capital calls / distributions,
                   commitment summaries (no per-company content)
  both          -> schedule of investments / fund holdings, OR anything
                   uncertain (the safe default)
  skip          -> cover pages, TOC, contact info, legal boilerplate

Commentary and table extraction receive only sections labelled
`commentary` or `both`.

Robust by design: ANY classifier failure, unparseable output, or missing label
falls back to `both`, so a section is never silently dropped.
"""
from __future__ import annotations

import json
import os
import re
from typing import Optional

import anthropic

from gp_notes.config import CLAUDE_MODEL
from gp_notes.llm.utils import response_text, temperature_kwargs, thinking_kwargs

_HEADING_RE = re.compile(r"^#{1,6}\s+\S", re.M)
_VALID_LABELS = {"commentary", "client_level", "both", "skip"}

# Routing classification model. Haiku is too unreliable at this task — it labels
# markdown-table company profiles "skip" ~50% of the time even with a strong
# prompt — so routing uses a Sonnet-tier model by default (overridable via env).
# This is a small per-doc classification call, independent of the per-run
# extraction model.
ROUTER_MODEL = os.getenv("GP_NOTES_SECTION_ROUTER_MODEL", CLAUDE_MODEL)

# Per-section context sent to the classifier, and how many sections per call.
# Bigger context + batching make labels far more reliable than one 160-char /
# all-sections-at-once call.
_SNIPPET_CHARS = 600
_BATCH_SIZE = 40

# Deterministic safety net: text that unambiguously marks a PORTFOLIO-COMPANY
# narrative/profile. A section matching this must never be dropped from the
# commentary track, so a `skip`/`client_level` label on such a section is
# overridden to `both` (see route_document). This can only ADD sections to the
# commentary track — never remove — so it cannot reduce recall.
_COMPANY_NARRATIVE_RE = re.compile(
    r"business overview|recent developments|company update|investment thesis|"
    r"investment highlights|key developments|business description|"
    r"headquartered in|manufacturer of|provider of|operator of|developer of|"
    r"leading provider|portfolio company|business performance",
    re.I,
)

# Routing is INCLUSION-based: extraction gets ONLY sections labelled
# `commentary` or `both`. Statements are excluded whether the classifier calls
# them `client_level` or `skip` — robust to the label drifting between those
# two even at temperature=0. Portfolio commentary is reliably labelled
# `commentary`, so this is stable.


def split_sections(md: str) -> list[dict]:
    """Split markdown into heading-delimited sections.

    Returns [{idx, heading, text}] where text includes the heading line and runs
    until the next heading. Any preamble before the first heading is section 0.
    A doc with no headings yields a single section.
    """
    if not md:
        return []
    # Heading start offsets.
    starts = [m.start() for m in _HEADING_RE.finditer(md)]
    if not starts:
        return [{"idx": 0, "heading": "(document)", "text": md}]
    bounds = []
    if starts[0] > 0:
        bounds.append((0, starts[0]))  # preamble
    for i, s in enumerate(starts):
        e = starts[i + 1] if i + 1 < len(starts) else len(md)
        bounds.append((s, e))
    out: list[dict] = []
    for idx, (s, e) in enumerate(bounds):
        text = md[s:e]
        first = text.lstrip().splitlines()[0] if text.strip() else ""
        heading = first.lstrip("#").strip()[:120] or "(preamble)"
        out.append({"idx": idx, "heading": heading, "text": text})
    return out


def _get_client() -> anthropic.Anthropic:
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        raise RuntimeError("ANTHROPIC_API_KEY not set")
    return anthropic.Anthropic(api_key=api_key, timeout=120.0, max_retries=2)


_CLASSIFY_PROMPT = """\
You route sections of a private-equity / LP investor report to extraction
pipelines. Label EACH section below with ONE of:

- "commentary"   : any section about a specific PORTFOLIO COMPANY or the fund's
                   strategy / market view. This INCLUDES a per-company profile or
                   write-up — a section headed by a company name giving its
                   Business Overview, what it does, sector, recent developments,
                   performance, or valuation discussion — EVEN IF laid out as a
                   table. Manager letters, market/macro commentary, "Company
                   Updates", "Recent Developments" are commentary.
- "client_level" : the FUND's or LP's FINANCIAL STATEMENTS, with no per-company
                   discussion — LP capital-account statement / statement of
                   changes in partners' capital; the fund's balance sheet /
                   statement of financial position / operations / cash flows /
                   financial highlights; capital-call & distribution notices;
                   commitment / unfunded / contributed / NAV summaries.
- "both"         : Schedule of Investments / portfolio-holdings tables, per-company
                   performance tables, OR anything you are NOT sure about.
- "skip"         : ONLY genuinely contentless pages — cover page, table of
                   contents, attachments list, contact / support info, "a new
                   document is available" notice, legal disclaimer / boilerplate.

CRITICAL:
- A section headed by a COMPANY NAME describing that company is "commentary", NOT
  "client_level". client_level is for the FUND/LP's own financial statements,
  never an individual company profile.
- When unsure between commentary and client_level, choose "both".
- NEVER "skip" a section that names a company or contains financial data.

Sections (index :: heading :: content):
{sections}

Output ONLY a JSON array, one object per section, no prose:
[{{"idx": 0, "label": "commentary|client_level|both|skip"}}, ...]
"""


def _classify_batch(batch: list[dict], cli: anthropic.Anthropic) -> dict:
    """Classify one batch of sections. Returns {idx: label}; on any failure the
    batch's sections are omitted so the caller defaults them to "both"."""
    lines = []
    for s in batch:
        snippet = " ".join(s["text"].split())[:_SNIPPET_CHARS]
        lines.append(f'[{s["idx"]}] {s["heading"]} :: {snippet}')
    prompt = _CLASSIFY_PROMPT.format(sections="\n".join(lines))
    resp = cli.messages.create(
        model=ROUTER_MODEL, max_tokens=4096,
        **thinking_kwargs(ROUTER_MODEL),
        **temperature_kwargs(ROUTER_MODEL),
        messages=[{"role": "user", "content": prompt}],
    )
    text = (response_text(resp) or "").strip()
    if text.startswith("```"):
        text = "\n".join(text.split("\n")[1:-1])
    s, e = text.find("["), text.rfind("]")
    arr = json.loads(text[s:e + 1]) if s >= 0 and e > s else []
    out: dict = {}
    for item in arr:
        if isinstance(item, dict):
            lab = str(item.get("label", "")).strip().lower()
            out[item.get("idx")] = lab if lab in _VALID_LABELS else "both"
    return out


def classify_sections(sections: list[dict], *, client: Optional[anthropic.Anthropic] = None) -> list[str]:
    """Return a label per section (same order), using ROUTER_MODEL over batches
    of _BATCH_SIZE with _SNIPPET_CHARS of context each. A failed batch defaults
    its sections to "both"; a total failure routes everything to "both" (no
    content dropped)."""
    n = len(sections)
    if n == 0:
        return []
    if n == 1:
        # Single section (e.g. a one-page CAS with no sub-headings): let both
        # tracks see it; their own logic handles what to extract.
        return ["both"]

    try:
        cli = client or _get_client()
    except Exception as e:
        print(f"  section_router: classification failed ({e}); routing ALL sections to BOTH tracks")
        return ["both"] * n

    by_idx: dict = {}
    for i in range(0, n, _BATCH_SIZE):
        batch = sections[i:i + _BATCH_SIZE]
        try:
            by_idx.update(_classify_batch(batch, cli))
        except Exception as e:
            print(f"  section_router: batch {i}-{i + len(batch)} failed ({e}); those sections -> BOTH")
    # Map back in order; anything missing/invalid -> "both" (safe default).
    return [by_idx.get(s["idx"], "both") for s in sections]


def route_document(md: str, *, client: Optional[anthropic.Anthropic] = None) -> dict:
    """Split + classify a document. Returns:
      {
        "commentary_text": str,   # sections for the commentary/table track
        "client_level_text": str, # LP-statement sections (observability only)
        "labels": [str],          # per-section label
        "stats": {...},           # counts per label + section count
      }
    On an empty/failed classify, both texts equal the full document.
    """
    sections = split_sections(md)
    if not sections:
        return {"commentary_text": md, "client_level_text": md, "labels": [], "stats": {"sections": 0}}
    labels = classify_sections(sections, client=client)

    # Deterministic safety net: never let a section that clearly contains
    # portfolio-COMPANY narrative be dropped from the commentary track. If the
    # classifier labelled such a section `skip` or `client_level`, override to
    # `both`. This can only ADD to the commentary track, never remove — so it
    # strictly increases commentary recall and cannot starve the client track.
    narrative_override = 0
    fixed: list[str] = []
    for s, l in zip(sections, labels):
        if l in ("skip", "client_level") and _COMPANY_NARRATIVE_RE.search(s["text"]):
            fixed.append("both")
            narrative_override += 1
        else:
            fixed.append(l)
    labels = fixed

    # Commentary/table track is INCLUSION-based: it receives only sections
    # confidently labelled `commentary` or `both`. This robustly excludes
    # LP<->fund statements whether the classifier calls them `client_level` OR
    # `skip` (the label drifts between those two even at temperature=0). The
    # portfolio-commentary sections are reliably labelled `commentary`, so this
    # is stable. cl_parts is returned only for observability.
    comm_parts = [s["text"] for s, l in zip(sections, labels) if l in ("commentary", "both")]
    cl_parts = [s["text"] for s, l in zip(sections, labels) if l in ("client_level", "both")]

    counts: dict[str, int] = {}
    for lab in labels:
        counts[lab] = counts.get(lab, 0) + 1

    return {
        "commentary_text": "\n\n".join(comm_parts).strip(),
        "client_level_text": "\n\n".join(cl_parts).strip(),
        "labels": labels,
        "stats": {
            "sections": len(sections),
            "label_counts": counts,
            "commentary_sections": len(comm_parts),
            "client_level_sections": len(cl_parts),
            "narrative_override": narrative_override,
            "router_model": ROUTER_MODEL,
        },
    }
