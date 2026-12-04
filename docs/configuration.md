# Configuration

Configuration lives in two files, both kept out of git:

| File | Holds | Template |
|---|---|---|
| `.env` | Secrets: API keys, database URLs with passwords | `.env.example` |
| `config/settings.yaml` | Everything else: source, holdings query, outputs, defaults | `config/settings.example.yaml` |

`settings.yaml` refers to secrets as `${VAR}`, or `${VAR:-default}` for an
optional value. To use a different settings file, pass `--settings path.yaml`
or set `GP_NOTES_SETTINGS`.

## Minimal setup

```yaml
client:
  name: Carnegie

source:
  type: factset
  factset: { ... }          # see docs/factset.md

holdings:
  type: sql
  sql:
    url: ${HOLDINGS_DB_URL}
    query: |
      SELECT fund_id AS ASSET_GUID, fund_name AS ASSET,
             position_id AS HOLDING_GUID, company_name AS HOLDING,
             as_of_date AS VALUATION_DATE
      FROM portfolio.fund_holdings
```

```bash
# .env
ANTHROPIC_API_KEY=sk-ant-...
LLAMA_CLOUD_API_KEY=llx-...
FACTSET_USERNAME=MYFIRM-123456
FACTSET_API_KEY=...
HOLDINGS_DB_URL=mssql+pyodbc://svc_user:***@sqlprod01/Portfolio?driver=ODBC+Driver+18+for+SQL+Server
```

Then run `gp-notes check`. It tests each connection and tells you what is missing.

## Sections

### `client`
`name` is written to `SOURCE_TABLE` on every row when your holdings query has
no `SOURCE_TABLE` column. Any short label works.

### `paths`
| Key | Default | Contents |
|---|---|---|
| `data_dir` | `data` | `pdfs/`: fetched PDFs, their parsed markdown, and `manifest.json` |
| `output_dir` | `output` | `runs/`, `combined_results.*`, `cache/` (matching caches), `run_logs/`, `jobs/` |

Relative paths are resolved from the repository root.

### `source`
`type: factset` or `type: local`. The FactSet section is covered in
[factset.md](factset.md). `local.directory` is scanned recursively for `*.pdf`.

### `holdings`
`type: sql` or `type: csv`. See [holdings_database.md](holdings_database.md).

### `storage`
`type: local` (default), `azure` or `s3`. With cloud storage, PDFs, parsed
markdown, results, run logs and matching caches are mirrored to a container or
bucket under `prefix`, and pulled back when missing locally. See
[storage.md](storage.md).

### `pipeline`
Defaults for every run. The CLI flags and the web app can override each one per run.

| Key | Values | Notes |
|---|---|---|
| `mode` | `both` (default), `commentary`, `tables` | `tables` skips sentiment |
| `parser` | `llamaparse` (default), `docling` | Docling is local and free; install with `pip install -e ".[docling]"` |
| `llamaparse_tier` | `agentic` (default), `cost_effective` | `cost_effective` is ~3x cheaper but can drop rows from dense tables |
| `extraction_model` / `matching_model` | a model id from `gp_notes/config.py:ALLOWED_MODELS`, or `null` | `null` uses the defaults below |
| `asset_prefix_aliases` | `{FILENAME_TOKEN: "Fund name prefix"}` | For acronyms that can't be derived from fund names, e.g. a renamed fund |

### `output`
| Key | Default | Notes |
|---|---|---|
| `write_xlsx` | `true` | An `.xlsx` beside every CSV |
| `database.enabled` | `false` | Also write rows to a table |
| `database.url` | | SQLAlchemy URL; can be the holdings database |
| `database.table` / `schema` | `GP_NOTES_RESULTS` / none | Created on first write |
| `database.if_exists` | `upsert` | `upsert`: rows already stored for the same PDFs are replaced, so re-runs and `combine` never duplicate rows. `replace`: rewrite the whole table on each write. `append`: plain insert |

## Engine defaults (`gp_notes/config.py`)

These rarely need changing. Each can be overridden by an environment variable.

| Setting | Default | Env var |
|---|---|---|
| Extraction model | `claude-sonnet-5-5` | `GP_NOTES_EXTRACTION_MODEL` |
| Matching model | `claude-haiku-5-5` | `GP_NOTES_MATCHING_MODEL` |
| Fuzzy match threshold | 86 | `GP_NOTES_MATCH_THRESHOLD` |
| Minimum confidence for a Claude holding match (lower is treated as no match) | 0.5 | `GP_NOTES_MIN_CLAUDE_MATCH_CONFIDENCE` |
| Section routing | on | `GP_NOTES_SECTION_ROUTING=0` turns it off |
| Batch API poll interval | 10s | `GP_NOTES_BATCH_POLL_INTERVAL` |
