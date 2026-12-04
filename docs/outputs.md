# Output files and columns

## Files

| Path | Contents |
|---|---|
| `output/runs/<pdf>_<ts>_results.csv` | Raw matched items, before consolidation (for auditing) |
| `output/runs/<pdf>_<ts>_results_consolidated.csv` / `.xlsx` | One row per fund × holding × date for that PDF |
| `output/runs/<pdf>_<ts>_results_run.json` | Run summary for that PDF (same content as the run log) |
| `output/combined_results.csv` / `.xlsx` | All PDFs combined: **the deliverable** |
| `output/run_logs/*.json` | One log per run: models, counts, timings, invariants, errors |
| `output/cache/name_mapping.json` | Learned company-name matches (edit to add manual aliases) |
| `output/cache/fund_mapping.json` | Learned fund-name matches |

## Columns (consolidated and combined files)

| Column | Description |
|---|---|
| `SOURCE_TABLE` | Book / client label from your holdings data |
| `ASSET_GUID`, `ASSET` | Matched fund (your id and name) |
| `ENTITY_GUID` | Your company id, if the holdings query returns one |
| `HOLDING_GUID`, `HOLDING` | Matched holding (your id and name); blank when unmatched |
| `GP Letter Date` | Period the commentary reports on (quarter-end) |
| `GP Clipped Commentary` | The GP's narrative about the company, verbatim |
| `Sentiment` | 1 (strongly negative) to 5 (strongly positive) |
| `Sentiment Reason` | One sentence explaining the score |
| `Table Data` | The company's rows from the report's tables, as markdown, one `###` section per source table |
| `Fundamentals` | Normalized financials grid (markdown). Every figure is verified verbatim against the source |
| `Fund Ownership %` | The fund's stake, when stated |
| `Holding Status`, `Holding Status Reason` | `current` (still held, including after partial exits), `fully_realized` or `unknown`, with the evidence |
| `INITIAL_ENTRY_DATE`, `FUND_INVESTMENT`, `REALIZED_PROCEEDS`, `GROSS_MOI`, `GROSS_IRR`, `EXIT_DATE` | Deal metrics as stated in the letter |
| `REVENUE_GROWTH`, `EARNINGS_GROWTH` | Growth as described in the narrative |
| `HOLDING_NAME_EXTRACTED`, `FUND_NAME_EXTRACTED` | Names exactly as written in the PDF |
| `VALUATION_DATE_MATCHED` | Nearest valuation date in your holdings data |
| `CONFIDENCE_SCORE` | Extractor's confidence (0–1) |
| `MATCH_TYPE`, `MATCH_SCORE` | How the holding was matched: `cached`, `exact`, `fuzzy`, `claude` or `no_match`, with the score |
| `PDF_FILENAME`, `EXTRACTED_AT` | Provenance (combined rows may list several PDFs, separated by ` \| `) |
| `VALIDATION_STATUS` | Combined file only: `ok`, or the failed checks |

In the database table, column names are upper-cased with spaces and symbols
replaced by `_` (for example `GP Clipped Commentary` becomes `GP_CLIPPED_COMMENTARY`).

## Reviewing quality

- Filter `MATCH_TYPE = no_match`. These are companies found in the letter but
  not in your holdings data, often new deals or naming differences. To teach the
  matcher a name, add it to `output/cache/name_mapping.json`, or fix the name in
  your database.
- Check `VALIDATION_STATUS != ok`.
- Run logs record `invariants.still_short_chunks`: table chunks whose extracted
  row count stayed below the source row count after a retry. Spot-check those PDFs.
