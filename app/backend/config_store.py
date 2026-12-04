"""Read and write the deployment configuration from the web app.

Two files are managed:

  .env                    secrets (API keys, database URLs). Values are never
                          sent back to the browser, only whether each is set
                          and a short masked preview.
  config/settings.yaml    everything else. Secret fields in it always hold a
                          `${ENV_VAR}` reference, never the value itself.

Saving either file updates the running process (os.environ / cached settings),
so changes apply without restarting the server.
"""

from __future__ import annotations

import os
import re
import shutil
from copy import deepcopy
from pathlib import Path
from typing import Any

import yaml

from gp_notes import config
from gp_notes.settings import DEFAULT_SETTINGS_PATH

ENV_PATH = config.PROJECT_ROOT / ".env"
EXAMPLE_SETTINGS_PATH = config.PROJECT_ROOT / "config" / "settings.example.yaml"

# Secrets the UI manages: env var -> label / help.
SECRETS: dict[str, dict[str, str]] = {
    "ANTHROPIC_API_KEY": {"label": "Anthropic API key", "group": "api",
                          "help": "Required. Used for extraction, matching, fundamentals and sentiment."},
    "LLAMA_CLOUD_API_KEY": {"label": "LlamaParse API key", "group": "api",
                            "help": "Required when the PDF parser is LlamaParse."},
    "FACTSET_USERNAME": {"label": "FactSet username (USERNAME-SERIAL)", "group": "factset",
                         "help": "For API-key authentication."},
    "FACTSET_API_KEY": {"label": "FactSet API key", "group": "factset",
                        "help": "Generated on developer.factset.com."},
    "FACTSET_OAUTH_CONFIG": {"label": "FactSet OAuth config file path", "group": "factset",
                             "help": "Path to the JSON config downloaded from the FactSet Developer Portal."},
    "AZURE_STORAGE_CONNECTION_STRING": {"label": "Azure Storage connection string", "group": "storage",
                                        "help": "From the storage account's Access keys page. Or leave empty and use "
                                                "the account URL with az login / managed identity."},
    "AWS_ACCESS_KEY_ID": {"label": "AWS access key id", "group": "storage",
                          "help": "Leave empty to use the standard AWS credential chain (profile, SSO, instance role)."},
    "AWS_SECRET_ACCESS_KEY": {"label": "AWS secret access key", "group": "storage",
                              "help": "Pairs with the access key id."},
    "HOLDINGS_DB_URL": {"label": "Holdings database URL", "group": "holdings",
                        "help": "SQLAlchemy URL, e.g. mssql+pyodbc://user:pass@host/db?driver=..."},
    "RESULTS_DB_URL": {"label": "Results database URL", "group": "output",
                       "help": "Where results are written when database output is enabled."},
}

# settings.yaml paths that must always reference an env var instead of a value.
SECRET_REFS: list[tuple[tuple[str, ...], str]] = [
    (("source", "factset", "auth", "username"), "${FACTSET_USERNAME}"),
    (("source", "factset", "auth", "api_key"), "${FACTSET_API_KEY}"),
    (("source", "factset", "auth", "oauth_config_file"), "${FACTSET_OAUTH_CONFIG:-}"),
    (("holdings", "sql", "url"), "${HOLDINGS_DB_URL}"),
    (("output", "database", "url"), "${RESULTS_DB_URL:-}"),
]

_ENV_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")


# ── secrets (.env) ───────────────────────────────────────────────────────────
def _mask(value: str) -> str:
    if len(value) <= 8:
        return "•" * len(value)
    return f"{value[:4]}…{value[-4:]}"


def _read_env_file() -> dict[str, str]:
    out: dict[str, str] = {}
    if not ENV_PATH.exists():
        return out
    for line in ENV_PATH.read_text().splitlines():
        m = _ENV_LINE.match(line)
        if m:
            val = m.group(2).split(" #", 1)[0].strip().strip('"').strip("'")
            out[m.group(1)] = val
    return out


def secrets_status() -> list[dict]:
    """Every managed secret with set/unset, a masked preview, and help text."""
    file_vals = _read_env_file()
    rows = []
    for key, meta in SECRETS.items():
        value = os.getenv(key) or file_vals.get(key) or ""
        rows.append({"key": key, **meta, "is_set": bool(value),
                     "preview": _mask(value) if value else None})
    return rows


def update_secrets(values: dict[str, str | None]) -> None:
    """Set (non-empty string) or clear (None / "") secrets in .env and os.environ.

    Unknown keys are rejected. Other lines in .env (comments, extra vars) are kept.
    """
    unknown = set(values) - set(SECRETS)
    if unknown:
        raise ValueError(f"Unknown secret(s): {sorted(unknown)}")
    for v in values.values():
        if v and ("\n" in v or "\r" in v):
            raise ValueError("Secret values cannot contain line breaks")

    lines = ENV_PATH.read_text().splitlines() if ENV_PATH.exists() else []
    remaining = dict(values)
    out: list[str] = []
    for line in lines:
        m = _ENV_LINE.match(line)
        if m and m.group(1) in remaining:
            key, val = m.group(1), remaining.pop(m.group(1))
            if val:
                out.append(f"{key}={_quote(val)}")
            continue  # cleared -> drop the line
        out.append(line)
    for key, val in remaining.items():
        if val:
            out.append(f"{key}={_quote(val)}")

    ENV_PATH.write_text("\n".join(out).rstrip() + "\n")
    try:
        ENV_PATH.chmod(0o600)
    except OSError:
        pass
    for key, val in values.items():
        if val:
            os.environ[key] = val
        else:
            os.environ.pop(key, None)


def _quote(value: str) -> str:
    return f'"{value}"' if re.search(r"[\s#'\"]", value) else value


# ── settings.yaml ────────────────────────────────────────────────────────────
def settings_path() -> Path:
    return Path(os.getenv("GP_NOTES_SETTINGS") or DEFAULT_SETTINGS_PATH)


def read_settings_raw() -> tuple[dict, bool]:
    """(settings dict with ${VAR} references intact, whether the file exists).

    Falls back to the example template when no settings file exists yet.
    """
    path = settings_path()
    exists = path.exists()
    src = path if exists else EXAMPLE_SETTINGS_PATH
    data = yaml.safe_load(src.read_text()) if src.exists() else {}
    return data or {}, exists


def read_settings_text() -> str:
    path = settings_path()
    src = path if path.exists() else EXAMPLE_SETTINGS_PATH
    return src.read_text() if src.exists() else ""


def _set_path(d: dict, keys: tuple[str, ...], value: Any) -> None:
    for k in keys[:-1]:
        if not isinstance(d.get(k), dict):
            d[k] = {}
        d = d[k]
    d[keys[-1]] = value


def _get_path(d: dict, keys: tuple[str, ...]) -> Any:
    for k in keys:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def _enforce_secret_refs(data: dict) -> dict:
    """Secret fields always point at env vars; a literal value typed there is refused."""
    data = deepcopy(data)
    for keys, ref in SECRET_REFS:
        current = _get_path(data, keys)
        if current not in (None, "", ref) and not (isinstance(current, str) and current.startswith("${")):
            raise ValueError(
                f"{'.'.join(keys)} must not contain a secret in settings.yaml. "
                f"Enter it under API keys & secrets instead."
            )
        _set_path(data, keys, ref)
    return data


def _validate(data: dict) -> None:
    """Parse with the real loader, so the UI can't save something the CLI rejects."""
    import tempfile

    from gp_notes.settings import load_settings
    with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as tmp:
        yaml.safe_dump(data, tmp, sort_keys=False)
    try:
        s = load_settings(tmp.name)
    except TypeError as e:  # unknown key in a section
        raise ValueError(f"Invalid settings: {e}") from e
    finally:
        Path(tmp.name).unlink(missing_ok=True)
    if s.source.type not in ("factset", "local"):
        raise ValueError("source.type must be 'factset' or 'local'")
    if s.holdings.type not in ("sql", "csv"):
        raise ValueError("holdings.type must be 'sql' or 'csv'")
    if s.pipeline.mode not in ("commentary", "tables", "both"):
        raise ValueError("pipeline.mode must be commentary, tables or both")


def write_settings(data: dict) -> Path:
    """Validate and save settings.yaml (previous version kept as settings.yaml.bak)."""
    data = _enforce_secret_refs(data)
    _validate(data)
    return _write(yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100))


def write_settings_text(text: str) -> Path:
    """Save raw YAML from the advanced editor (same validation as the form)."""
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        raise ValueError(f"YAML syntax error: {e}") from e
    if not isinstance(data, dict):
        raise ValueError("settings.yaml must be a mapping at the top level")
    for keys, ref in SECRET_REFS:
        current = _get_path(data, keys)
        if current not in (None, "") and not (isinstance(current, str) and current.startswith("${")):
            raise ValueError(f"{'.'.join(keys)} must reference an env var (e.g. {ref}), not a literal secret")
    _validate(data)
    return _write(text)


def _write(text: str) -> Path:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        shutil.copy2(path, path.with_suffix(path.suffix + ".bak"))
    path.write_text(text)
    return path
