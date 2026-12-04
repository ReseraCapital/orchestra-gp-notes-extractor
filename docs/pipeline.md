# How the pipeline works

One document goes through the stages below (`gp_notes/pipeline.py`). The web
app's progress stepper shows the same stage names.

```
[scope] ─► fetch ─► parse ─► extract_commentary ┐                ┌─► consolidate ─► fundamentals ─► sentiment ─► write
                             extract_tables     ┘─► match_* ─────┘
                             (in parallel)          (in parallel)
```

Flowcharts of every stage are in [architecture.md](architecture.md).

## 1. Scope: which funds is this document about?
`matching/scope.py`. Resolution order:

1. Fund ids supplied by the source: exactly those funds.
2. A fund name supplied by the source (e.g. FactSet's entity tag): matched to a
   fund and scoped to that **one** fund.
3. The filename: an explicit alias, then a GP name in the filename, then Claude
   given your fund list, then an acronym derived from the fund names.

A document whose fund can't be identified is **skipped before fetching or
parsing**, so it costs nothing. Batch runs retry skipped documents once at the end, because a
fund prefix learned from a later file can resolve an earlier one.

## 2. Fetch
The PDF is downloaded from FactSet (or copied from the local folder) into
`data/pdfs/`. A downloaded PDF is never fetched twice. `data/pdfs/manifest.json`
keeps the source metadata (fund name, date) for later runs.

## 3. Parse: PDF to markdown
`parsing/parser.py`. **LlamaParse** (hosted, the default) keeps column
structure on dense schedule tables. **Docling** runs locally for free, with a
watermark-strip pass first. Markdown is cached beside the PDF per parser and
tier, so re-runs never pay for a second parse.

## 4. Section routing
`extraction/section_router.py`. Claude labels each section, and LP-level
sections (capital account statements, capital calls, distribution notices) are
dropped before extraction. If routing fails, the full document is used.

## 5. Extraction: commentary and tables, in parallel
Both use the **Anthropic Batch API** (half the price of synchronous calls) with prompt caching.

- **Commentary** (`extraction/commentary.py`): every ~50k-character chunk is
  submitted twice in one batch and the two passes are merged, so a company
  missed by one pass is caught by the other. For each company it extracts the GP's
  narrative verbatim, plus holding status, entry/exit dates, invested capital,
  proceeds, MOIC/IRR and growth mentions.
- **Tables** (`extraction/tables.py`): 40k-character chunks with a 64k
  output-token cap, sized so dense schedules don't truncate. A row-count guard
  compares extracted rows with the rows in the source table and retries short chunks.

The fund's holdings list is shown to the model as a recognition aid.
Report-period evidence (filename date, dominant heading date, body scan;
`extraction/dates.py`) is passed in so each section is dated by what it reports
on, not by when the letter was sent.

## 6. Matching
`matching/assets.py`, for every extracted item:

1. **Fund**: if the item names a fund, resolve it (`matching/funds.py`:
   persistent cache, then exact normalized match, then manager shortcut such as
   "Fund V" for that manager's fifth fund, then Claude).
2. **Holding**: match the company only **inside that fund**
   (`matching/holdings.py`: persistent cache, then fuzzy match at 86 or above,
   then Claude, which recognizes rebrands, subsidiaries and DBA names; Claude
   answers below 0.5 confidence count as no match). A company
   not found in the named fund stays `no_match`. It is never attached to an
   unrelated fund that happens to hold a company with the same name.
3. **Date**: snapped to the nearest valuation date you hold.

Unmatched items are kept (with `MATCH_TYPE = no_match`) so they can be reviewed.
Matches are cached in `output/cache/`. Delete those files to force re-matching.

## 7. Consolidate
`postprocess/consolidate.py`. Table rows are merged onto their commentary rows
(same fund, holding and date). Duplicates are collapsed to **one row per
(fund, holding, valuation date)**: overlapping commentaries are merged by Claude
(cheap model), and holding status is decided by vote.

## 8. Fundamentals
`extraction/fundamentals.py`. A fixed-row markdown grid per company: Revenue,
EBITDA, EBITDA margin, net debt, net leverage, EV, EV/EBITDA, growth, plus
**Fund Ownership %**. The model only lifts raw figures, and each figure must
appear **verbatim** in that company's table data or commentary, or it is
dropped. Every ratio is computed in Python, never by the model.

## 9. Sentiment
`postprocess/sentiment.py`, for commentary runs only. Each commentary is scored
1–5 (5 = strongly positive) with a one-sentence reason, via the Batch API.

## 10. Write
`output/`. Writes the per-PDF CSV and XLSX in display format, optionally a
database table, a run log in `output/run_logs/`, and a sidecar next to the CSVs.

## Combine
`gp-notes combine` (`postprocess/combine.py`) merges every PDF's latest run into
`output/combined_results.csv`:
- re-running a PDF replaces its earlier rows
- a company-quarter reported in several PDFs collapses to one row: the strongest
  sentiment wins, commentaries are concatenated, and source filenames are listed
- `VALIDATION_STATUS` flags implausible values (out-of-range MOIC or IRR, bad dates)

## Models

| Task | Default model |
|---|---|
| Commentary, tables, fundamentals, sentiment, section routing | `claude-sonnet-5-5` |
| Fund/holding matching, fund scoping, commentary merging | `claude-haiku-5-5` |

Change these in `gp_notes/config.py`, through environment variables, or per run.

## Cost and time drivers

- **Parsing**: LlamaParse agentic is about 1.25 cents per page (cached afterwards).
  Docling is free.
- **Extraction**: proportional to document length. The Batch API halves token
  prices but adds queueing latency, typically minutes per stage and more under load.
- **Matching**: mostly cache and fuzzy hits after the first run; Claude is called
  only for names it hasn't seen.
- Filter non-commentary documents (capital calls, K-1s) out at the source. See
  `filters` in [factset.md](factset.md).
