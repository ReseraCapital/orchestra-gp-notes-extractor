# Troubleshooting

Start with `gp-notes check`. It tests every connection and names what's missing.

## FactSet

| Symptom | Cause / fix |
|---|---|
| `401` / `403 ... entitled` | Wrong `USERNAME-SERIAL`/key, the key is IP-restricted to another machine, or the account isn't entitled to that API. Confirm with FactSet. |
| `search.path is required` | Fill in the `source.factset.search` section ([factset.md](factset.md)). |
| `0 document(s) matched` | Check `results_path` (wrong path returns nothing), the date params, and `filters`. Run `check` to see the first page. |
| `did not return a PDF` | The download endpoint returned an error page or JSON. Check `download.path` / `fields.download_url`. |
| Timeouts | Raise `factset.timeout_seconds`; set `factset.proxy` behind a corporate proxy. |

## Holdings database

| Symptom | Cause / fix |
|---|---|
| `missing required column(s)` | Alias the columns in your query or use `holdings.columns`. The error lists what was returned. |
| `No module named pyodbc` (or similar) | Install the driver for your database ([holdings_database.md](holdings_database.md)). |
| Login errors | URL-encode special characters in the password inside the URL. |

## Pipeline

| Symptom | Cause / fix |
|---|---|
| `SKIPPED: could not identify the fund(s)` | Neither the source metadata nor the filename could be tied to a fund name in your holdings data. Fix the fund name in your database, map FactSet's fund tag (`fields.fund_name`), or add an alias under `pipeline.asset_prefix_aliases`. |
| Few or no table rows | Usually the wrong fund scope (holdings from a different manager). Check `scope` in the run log. Dense tables parse better with `parser: llamaparse`, tier `agentic`. |
| Many `no_match` rows | Companies missing from your holdings query (check its filters), or naming differences. Add aliases in `output/cache/name_mapping.json`. |
| A wrong match persists | It's cached. Delete its entry from `output/cache/name_mapping.json` or `fund_mapping.json` and re-run. |
| Runs are slow | Batch API queueing is normal (minutes per stage). Commentary and table extraction already run concurrently. |
| `ANTHROPIC_API_KEY not set` | Add it to `.env` in the repo root. |
| LlamaParse errors | Check `LLAMA_CLOUD_API_KEY` and credit, or switch to `--parser docling` (`pip install -e ".[docling]"`). |

## Re-running

- Re-running a PDF writes a new timestamped result. `combine` keeps only the newest run of each PDF.
- Parsed markdown is cached as `data/pdfs/<name>.llamaparse.md` (or `.md` for Docling).
  Delete it to force a re-parse.

## Logs

- CLI: printed to the console; `gp-notes logs` lists past runs.
- Each run: `output/run_logs/<timestamp>_<pdf>.json`
- Web app: the Logs page, and the live job view.
