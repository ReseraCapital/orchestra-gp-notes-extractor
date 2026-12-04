"""Deployment settings, loaded from `config/settings.yaml`.

The YAML file says where PDFs come from (FactSet or a local folder), where
reference holdings come from (a SQL database or a CSV), where files are stored
(local disk, Azure Blob or S3), and where results go.
Secrets never live in the YAML: write `${ENV_VAR}` and keep the value in `.env`.

    settings = load_settings()            # config/settings.yaml (or $GP_NOTES_SETTINGS)
    settings.source.type                  # "factset" | "local"
    settings.holdings.sql["url"]          # with ${VAR} already expanded

See `config/settings.example.yaml` for every option, documented inline.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

from gp_notes import config

DEFAULT_SETTINGS_PATH = config.PROJECT_ROOT / "config" / "settings.yaml"

_ENV_REF = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


def _expand_env(value: Any) -> Any:
    """Replace `${VAR}` / `${VAR:-default}` in every string, recursively."""
    if isinstance(value, str):
        return _ENV_REF.sub(lambda m: os.getenv(m.group(1)) or (m.group(2) or ""), value)
    if isinstance(value, dict):
        return {k: _expand_env(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_expand_env(v) for v in value]
    return value


@dataclass
class SourceSettings:
    """Where PDFs come from."""
    type: str = "local"                      # "factset" | "local"
    local: dict = field(default_factory=dict)
    factset: dict = field(default_factory=dict)


@dataclass
class HoldingsSettings:
    """Where reference holdings (funds and their portfolio companies) come from."""
    type: str = "csv"                        # "sql" | "csv"
    sql: dict = field(default_factory=dict)
    csv: dict = field(default_factory=dict)
    # Maps your column names to the names the pipeline expects, e.g.
    # {"FUND_ID": "ASSET_GUID"}. Columns already named correctly need no entry.
    columns: dict = field(default_factory=dict)


@dataclass
class StorageSettings:
    """Where PDFs, parsed markdown and results are kept durably.

    "local" keeps everything on this machine. "azure" / "s3" mirror the data
    and output folders to a container / bucket under `prefix`, and pull files
    back down when they are missing locally (new machine, cleaned disk).
    """
    type: str = "local"                      # "local" | "azure" | "s3"
    prefix: str = "gp-notes"
    azure: dict = field(default_factory=dict)
    s3: dict = field(default_factory=dict)


@dataclass
class PipelineSettings:
    mode: str = "both"                       # "commentary" | "tables" | "both"
    parser: str | None = None                # None -> config.DEFAULT_PDF_PARSER
    llamaparse_tier: str | None = None       # None -> config.DEFAULT_LLAMAPARSE_TIER
    extraction_model: str | None = None      # None -> config.CLAUDE_MODEL
    matching_model: str | None = None        # None -> config.CLAUDE_MODEL_CHEAP
    # Filename token -> fund-name prefix, for acronyms that can't be derived
    # from the fund names themselves (e.g. a fund that was renamed).
    asset_prefix_aliases: dict = field(default_factory=dict)


@dataclass
class DatabaseOutputSettings:
    enabled: bool = False
    url: str = ""
    table: str = "GP_NOTES_RESULTS"
    schema: str | None = None
    if_exists: str = "upsert"                # "upsert" | "replace" | "append"


@dataclass
class OutputSettings:
    write_xlsx: bool = True
    database: DatabaseOutputSettings = field(default_factory=DatabaseOutputSettings)


@dataclass
class Settings:
    client: str = "default"
    data_dir: Path = config.DATA_DIR
    output_dir: Path = config.OUTPUT_DIR
    source: SourceSettings = field(default_factory=SourceSettings)
    holdings: HoldingsSettings = field(default_factory=HoldingsSettings)
    storage: StorageSettings = field(default_factory=StorageSettings)
    pipeline: PipelineSettings = field(default_factory=PipelineSettings)
    output: OutputSettings = field(default_factory=OutputSettings)

    # Derived locations -------------------------------------------------------
    @property
    def pdf_dir(self) -> Path:
        """Where fetched PDFs (and their parsed markdown) are cached."""
        return self.data_dir / "pdfs"

    @property
    def runs_dir(self) -> Path:
        """Per-document result CSVs."""
        return self.output_dir / "runs"

    @property
    def cache_dir(self) -> Path:
        """Persistent name/fund matching caches."""
        return self.output_dir / "cache"

    @property
    def log_dir(self) -> Path:
        return self.output_dir / "run_logs"

    @property
    def jobs_dir(self) -> Path:
        """Web-app job status files."""
        return self.output_dir / "jobs"


def _resolve_path(value: str | None, default: Path) -> Path:
    if not value:
        return default
    p = Path(value).expanduser()
    return p if p.is_absolute() else config.PROJECT_ROOT / p


def load_settings(path: str | Path | None = None) -> Settings:
    """Load settings from YAML (after loading `.env` into the environment).

    Resolution order for the file: the `path` argument, then the
    `GP_NOTES_SETTINGS` environment variable, then `config/settings.yaml`.
    """
    load_dotenv(config.PROJECT_ROOT / ".env")
    path = Path(path or os.getenv("GP_NOTES_SETTINGS") or DEFAULT_SETTINGS_PATH)
    if not path.exists():
        raise FileNotFoundError(
            f"Settings file not found: {path}. Copy config/settings.example.yaml "
            f"to config/settings.yaml and fill it in (see docs/configuration.md)."
        )
    raw = _expand_env(yaml.safe_load(path.read_text()) or {})

    paths = raw.get("paths") or {}
    out = raw.get("output") or {}
    db = out.get("database") or {}
    return Settings(
        client=(raw.get("client") or {}).get("name", "default"),
        data_dir=_resolve_path(paths.get("data_dir"), config.DATA_DIR),
        output_dir=_resolve_path(paths.get("output_dir"), config.OUTPUT_DIR),
        source=SourceSettings(**(raw.get("source") or {})),
        holdings=HoldingsSettings(**(raw.get("holdings") or {})),
        storage=StorageSettings(**(raw.get("storage") or {})),
        pipeline=PipelineSettings(**(raw.get("pipeline") or {})),
        output=OutputSettings(
            write_xlsx=out.get("write_xlsx", True),
            database=DatabaseOutputSettings(**db),
        ),
    )
