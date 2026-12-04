"""Static engine constants: models, thresholds, parser defaults, paths.

Anything a deployment needs to change (data sources, database connections,
output targets) lives in `config/settings.yaml` and is loaded by
`gp_notes.settings`. This module only holds engine tuning knobs. Each one can
be overridden with an environment variable of the same name.
"""

import os
from pathlib import Path


def _env(name: str, default: str) -> str:
    value = os.getenv(name)
    return value if value not in (None, "") else default


# ── Paths ────────────────────────────────────────────────────────────────────
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(_env("GP_NOTES_DATA_DIR", str(PROJECT_ROOT / "data")))
OUTPUT_DIR = Path(_env("GP_NOTES_OUTPUT_DIR", str(PROJECT_ROOT / "output")))

# ── Claude models ────────────────────────────────────────────────────────────
# Extraction, consolidation, fundamentals and sentiment.
CLAUDE_MODEL = _env("GP_NOTES_EXTRACTION_MODEL", "claude-sonnet-5-5")
# Holding / fund name matching and commentary merging (high volume, cheap).
CLAUDE_MODEL_CHEAP = _env("GP_NOTES_MATCHING_MODEL", "claude-haiku-5-5")

# Only these ids are accepted when a run overrides its model (CLI flag or the
# web app), so a typo can't send an arbitrary model string to the API.
ALLOWED_MODELS = (
    "claude-opus-5-5",
    "claude-sonnet-5-5",
    "claude-haiku-5-5",
    "claude-sonnet-5",
    "claude-opus-4-8",
    "claude-sonnet-4-6",
    "claude-haiku-4-5",
)

# Seconds between Anthropic Batch API status polls.
BATCH_POLL_INTERVAL = int(_env("GP_NOTES_BATCH_POLL_INTERVAL", "10"))

# ── PDF parsing ──────────────────────────────────────────────────────────────
# "llamaparse": hosted, best table fidelity on dense schedules (needs
#               LLAMA_CLOUD_API_KEY).
# "docling":    local and free; a watermark-strip pass runs first.
DEFAULT_PDF_PARSER = _env("GP_NOTES_PDF_PARSER", "llamaparse")

# LlamaParse tier (only used when the parser is "llamaparse"):
#   "agentic"        best table fidelity (~1.25 cents/page). Default.
#   "cost_effective" ~3.3x cheaper; fine for prose, can lose rows on dense tables.
DEFAULT_LLAMAPARSE_TIER = _env("GP_NOTES_LLAMAPARSE_TIER", "agentic")
ALLOWED_LLAMAPARSE_TIERS = ("agentic", "cost_effective")

# ── Matching ─────────────────────────────────────────────────────────────────
# Minimum rapidfuzz token_sort_ratio for a fuzzy holding match. 86 excludes
# known false positives such as "Cloud Software Group" -> "Coupa Software" (85.7).
MATCH_THRESHOLD = int(_env("GP_NOTES_MATCH_THRESHOLD", "86"))
# Claude holding matches below this confidence are treated as no match (Claude
# sometimes names its "closest" candidate while saying it is not the same company).
MIN_CLAUDE_MATCH_CONFIDENCE = float(_env("GP_NOTES_MIN_CLAUDE_MATCH_CONFIDENCE", "0.5"))

# Section routing trims client-level sections (capital account statements and
# similar) out of the commentary/table input. Set GP_NOTES_SECTION_ROUTING=0
# to feed the full document instead.
SECTION_ROUTING_ENABLED = _env("GP_NOTES_SECTION_ROUTING", "1") != "0"
