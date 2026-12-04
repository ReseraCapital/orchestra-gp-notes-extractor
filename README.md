# GP Notes Extractor

Reads GP letters and quarterly investor reports (PDF) and produces one row per
**fund × portfolio company × quarter** containing:

| Output | What it is |
|---|---|
| **GP commentary** | The GP's narrative about the company, clipped verbatim from the letter |
| **Sentiment** | A 1–5 score (5 = strongly positive) with a one-sentence reason |
| **Table data** | The company's rows from the report's tables, as markdown |
| **Fundamentals** | A normalized grid: revenue, EBITDA, margin, growth, net debt, leverage, EV, EV/EBITDA |
| **Fund ownership %** | The fund's stake in the company, when the report states it |
| **Holding status** | Current or fully realized, with the reason |
| **Deal metrics** | Entry date, invested capital, realized proceeds, gross MOIC/IRR, exit date |

Every row is matched to **your** fund and holding identifiers, taken from your
holdings database, so the output joins straight onto your own data.

```
FactSet API ──► PDF ──► markdown ──► Claude extraction ──► match to your holdings DB ──► CSV / XLSX / DB table
                         (LlamaParse     (commentary +        (funds, then companies)
                          or Docling)     tables, in parallel)
```

## Quick start

```bash
# 1. Install (Python 3.11+)
python3.11 -m venv .venv && source .venv/bin/activate
pip install -e ".[app]"                # add ,docling for local PDF parsing

# 2. Configure
cp .env.example .env                   # API keys and database URLs
cp config/settings.example.yaml config/settings.yaml
#    then edit: source (FactSet), holdings (your DB query), output

# 3. Verify the connections
gp-notes check

# 4. Run
gp-notes fetch --since 2026-07-01      # download new letters from FactSet
gp-notes run --all --combine           # extract every cached PDF, then combine
```

Results land in `output/` (and, if configured, in Azure Blob or S3; see
[docs/storage.md](docs/storage.md)):
- `output/runs/<pdf>_<timestamp>_results_consolidated.csv` (and `.xlsx`): one file per PDF
- `output/combined_results.csv` (and `.xlsx`): all PDFs together, the deliverable
- plus your database table, if `output.database.enabled` is set

To use the web app instead: run `gp-notes serve` and open http://127.0.0.1:8765.
On first run it opens a setup checklist; API keys and every setting can be
entered on the **Settings** page (see [app/README.md](app/README.md)). The
**Documentation** page in the app has the same flow charts as
[docs/architecture.md](docs/architecture.md). The API reference is at `/api/docs`.

## Documentation

| Doc | Read it when |
|---|---|
| [docs/architecture.md](docs/architecture.md) | **Flow charts** of the system, the pipeline, fund scoping, matching and combine |
| [docs/configuration.md](docs/configuration.md) | Setting up `settings.yaml` and `.env` |
| [docs/factset.md](docs/factset.md) | Connecting the FactSet API |
| [docs/holdings_database.md](docs/holdings_database.md) | Connecting your holdings database |
| [docs/storage.md](docs/storage.md) | Keeping PDFs, markdown and results in Azure Blob or S3 |
| [docs/pipeline.md](docs/pipeline.md) | Understanding what each stage does, and the costs |
| [docs/outputs.md](docs/outputs.md) | Reading the output columns |
| [docs/troubleshooting.md](docs/troubleshooting.md) | Something is off |

## CLI

| Command | Does |
|---|---|
| `gp-notes check` | Checks API keys, the holdings DB, the PDF source and the results DB |
| `gp-notes fetch [--since D] [--until D] [--limit N]` | Downloads PDFs from the source into `data/pdfs/` |
| `gp-notes list` | Lists cached PDFs |
| `gp-notes run FILE... \| --all \| --fetch [--since D]` | Runs the pipeline. Options: `--mode commentary\|tables\|both`, `--parser`, `--no-db`, `--combine` |
| `gp-notes combine [--write-db]` | Merges per-PDF results into `combined_results.csv` |
| `gp-notes sync --up \| --down` | Copies files to / from cloud storage (Azure Blob or S3) |
| `gp-notes logs` | Shows recent run logs |
| `gp-notes serve` | Starts the web app |

## Repository layout

```
gp_notes/                    the engine (a Python package)
├── cli.py                   command-line entry point
├── settings.py              loads config/settings.yaml + .env
├── config.py                engine constants: models, thresholds, parser defaults
├── pipeline.py              orchestration: one document, or a batch
├── sources/                 WHERE PDFs COME FROM
│   ├── base.py              SourceDocument + DocumentSource contract + manifest
│   ├── factset.py           FactSet REST connector (api_key or OAuth)
│   └── local.py             a local / network folder
├── holdings/                WHERE REFERENCE HOLDINGS COME FROM
│   ├── base.py              the 5-column contract + validation
│   ├── sql.py               any SQLAlchemy database
│   └── csv_file.py          a CSV / Excel file
├── storage/                 OPTIONAL CLOUD STORAGE for PDFs, markdown and results
│   ├── base.py              object-store contract + local<->cloud mirror
│   ├── azure.py             Azure Blob Storage
│   └── s3.py                Amazon S3 / S3-compatible
├── parsing/                 PDF -> markdown (LlamaParse or Docling, cached)
├── extraction/              Claude extraction
│   ├── commentary.py        GP narrative per company (dual-pass, Batch API)
│   ├── tables.py            table rows per company (Batch API)
│   ├── fundamentals.py      normalized financials grid + ownership %
│   ├── section_router.py    drops capital-account / LP statement sections
│   ├── dates.py             which quarter the report covers
│   └── invariants.py, unit_scale.py   numeric guards
├── matching/                extracted names -> your fund + holding ids
│   ├── scope.py             which funds a PDF is about
│   ├── funds.py             fund-name matching (cache -> exact -> Claude)
│   ├── holdings.py          company-name matching (cache -> fuzzy -> Claude)
│   └── assets.py            per-item matching strategy
├── postprocess/             consolidate, sentiment, combine, validation
├── output/                  display schema, CSV/XLSX/DB writers, run logs
├── llm/                     Claude API helpers (Batch API polling, prompt caching)
└── status.py                live progress for the web app
app/                         web app (FastAPI backend + React frontend)
config/settings.example.yaml all deployment settings, documented inline
docs/                        the guides above
tests/                       offline tests (no API calls): `pytest`
```

## Requirements

- Python 3.11+
- An Anthropic API key (Claude), plus a LlamaParse key if you use the hosted parser
- FactSet API credentials entitled to the document endpoint you use
- Read access to your holdings database (any database SQLAlchemy supports)
- Node 18+, only if you rebuild the web app's frontend
