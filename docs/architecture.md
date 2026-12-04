# Architecture and flow charts

Diagrams of how the system fits together and how one document moves through it.
They render on GitHub, GitLab, Azure DevOps and in VS Code (Mermaid). The web
app's **Documentation** page shows the same flows.

- [1. System architecture](#1-system-architecture)
- [2. First-time setup](#2-first-time-setup)
- [3. Typical workflow](#3-typical-workflow)
- [4. Extraction pipeline (one document)](#4-extraction-pipeline-one-document)
- [5. Fund scoping](#5-fund-scoping)
- [6. Matching](#6-matching)
- [7. Consolidate, fundamentals, sentiment](#7-consolidate-fundamentals-sentiment)
- [8. Combine](#8-combine)
- [9. Web app: how a job runs](#9-web-app-how-a-job-runs)
- [10. Configuration and secrets](#10-configuration-and-secrets)
- [11. Module reference](#11-module-reference)

Cloud storage (Azure Blob / S3) has its own diagram in [storage.md](storage.md).

---

## 1. System architecture

One Python package, `gp_notes/`, does the work. The web app and the CLI are two
ways to drive it.

```mermaid
flowchart TB
    subgraph entry["Entry points"]
        UI["Web app<br/><small>React UI · gp-notes serve</small>"]
        CLI["Command line<br/><small>gp-notes fetch / run / combine</small>"]
    end

    API["FastAPI backend<br/><small>app/backend · one job at a time · live progress (SSE)</small>"]
    PIPE["gp_notes pipeline<br/><small>scope → fetch → parse → extract → match →<br/>consolidate → fundamentals → sentiment → write</small>"]

    subgraph ext["External services"]
        FS[("FactSet API<br/><small>GP letter PDFs</small>")]
        HDB[("Holdings database<br/><small>your funds & companies · read-only</small>")]
        ANT["Anthropic API<br/><small>Claude: extraction, matching, scoring</small>"]
        LP["LlamaParse<br/><small>PDF → markdown (or local Docling)</small>"]
    end

    subgraph out["Outputs"]
        FILES["CSV / XLSX<br/><small>per document + combined</small>"]
        RDB[("Results database<br/><small>optional</small>")]
    end

    CS[("Cloud storage<br/><small>Azure Blob or S3 · optional<br/>PDFs, markdown, results, caches</small>")]

    UI --> API --> PIPE
    CLI --> PIPE
    FS --> PIPE
    HDB --> PIPE
    PIPE <--> ANT
    PIPE <--> LP
    PIPE --> FILES
    PIPE --> RDB
    PIPE <-->|"mirror"| CS

    classDef entry fill:#13141a,color:#fff,stroke:#13141a
    classDef app fill:#eff6ff,stroke:#93c5fd,color:#1e3a8a
    classDef src fill:#fffbeb,stroke:#fcd34d,color:#78350f
    classDef data fill:#f0fdfa,stroke:#5eead4,color:#134e4a
    classDef ai fill:#faf5ff,stroke:#d8b4fe,color:#581c87
    classDef outc fill:#ecfdf5,stroke:#6ee7b7,color:#064e3b
    class UI,CLI entry
    class API,PIPE app
    class FS src
    class HDB data
    class ANT,LP ai
    class FILES,RDB,CS outc
```

---

## 2. First-time setup

Done once in **Settings** (or by editing `.env` and `config/settings.yaml`).
Every section has a Test button; `gp-notes check` tests everything from the CLI.

```mermaid
flowchart LR
    A["1 · API keys<br/><small>Anthropic (+ LlamaParse)</small>"] --> B["2 · PDF source<br/><small>FactSet credentials,<br/>search + download endpoints,<br/>field mapping</small>"]
    B --> C["3 · Holdings database<br/><small>connection URL + query<br/>returning 5 columns</small>"]
    C --> D["4 · Save & test<br/><small>setup checklist turns green</small>"]
```

---

## 3. Typical workflow

```mermaid
flowchart LR
    F["Fetch<br/><small>Documents → Fetch new<br/>gp-notes fetch</small>"] --> R["Run<br/><small>Documents → Run extraction<br/>gp-notes run</small>"]
    R --> W["Watch<br/><small>Jobs page:<br/>stages + live log</small>"]
    W --> V["Review<br/><small>Results per document<br/>check no_match rows</small>"]
    V --> C["Combine<br/><small>combined_results.csv/.xlsx<br/>gp-notes combine</small>"]
    V -.->|"fix a name / alias, re-run"| R
```

---

## 4. Extraction pipeline (one document)

`gp_notes/pipeline.py`. Each box is a stage in the Jobs stepper. Claude stages
use the Anthropic Batch API (half price, some queueing) with prompt caching.

```mermaid
flowchart TB
    S["<b>Fund scope</b><br/><small>which funds is this document about?<br/>matching/scope.py</small>"]
    SKIP["Skipped<br/><small>no cost · retried once at end of batch</small>"]
    F["<b>Fetch</b><br/><small>FactSet → data/pdfs/ · skipped if already downloaded</small>"]
    P["<b>Parse</b><br/><small>LlamaParse or Docling → markdown · cached beside the PDF</small>"]
    RT["<b>Section routing</b><br/><small>drop LP capital-account statements,<br/>capital calls, distribution notices</small>"]

    subgraph parallel["Run at the same time"]
        direction LR
        subgraph c["Commentary"]
            EC["<b>Extract commentary</b><br/><small>~50k-char chunks · two passes merged<br/>verbatim narrative, status, deal metrics</small>"]
            MC["<b>Match</b><br/><small>company → fund + holding</small>"]
            EC --> MC
        end
        subgraph t["Tables"]
            ET["<b>Extract tables</b><br/><small>40k-char page-aligned chunks<br/>row-count guard retries short chunks</small>"]
            MT["<b>Match</b><br/><small>same logic</small>"]
            ET --> MT
        end
    end

    CO["<b>Consolidate</b><br/><small>tables merged onto commentary rows<br/>one row per (fund, holding, valuation date)</small>"]
    FU["<b>Fundamentals</b><br/><small>normalized grid + ownership %<br/>figures verified verbatim</small>"]
    SE["<b>Sentiment</b><br/><small>1–5 + reason · commentary runs only</small>"]
    WR["<b>Write</b><br/><small>output/runs/*.csv/.xlsx · optional DB table · run log</small>"]
    CACHE[("output/cache/<br/>name & fund mappings")]

    S -- "fund found" --> F
    S -- "no fund" --> SKIP
    F --> P --> RT
    RT --> EC
    RT --> ET
    MC --> CO
    MT --> CO
    CO --> FU --> SE --> WR
    MC -.->|"read / learn"| CACHE
    MT -.->|"read / learn"| CACHE

    classDef data fill:#f0fdfa,stroke:#5eead4,color:#134e4a
    classDef src fill:#fffbeb,stroke:#fcd34d,color:#78350f
    classDef parse fill:#eff6ff,stroke:#93c5fd,color:#1e3a8a
    classDef ai fill:#faf5ff,stroke:#d8b4fe,color:#581c87
    classDef post fill:#ecfdf5,stroke:#6ee7b7,color:#064e3b
    classDef bad fill:#fef2f2,stroke:#fca5a5,color:#7f1d1d
    classDef ink fill:#13141a,color:#fff,stroke:#13141a
    class S data
    class F src
    class P parse
    class RT,EC,ET,MC,MT ai
    class CO,FU,SE post
    class SKIP bad
    class WR ink
```

**Report date.** A filename often carries the *issue* quarter while the body
reports the prior quarter-end. The extractors receive three signals (filename
date, most common heading date, body scan, from `extraction/dates.py`) and date
each section by what it reports on. Each date is then snapped to the nearest
valuation date in your holdings data.

---

## 5. Fund scoping

`matching/scope.py`. The first rule that succeeds wins. A short, relevant
holdings list makes extraction and matching more accurate.

```mermaid
flowchart TB
    START(["Document"]) --> A{"Source gave<br/>fund ids?"}
    A -- yes --> SA["Scope = exactly those funds"]
    A -- no --> B{"Source gave a<br/>fund name?"}
    B -- "yes, and it matches a fund" --> SB["Scope = that one fund<br/><small>(pinned: every item matched inside it)</small>"]
    B -- "no / no match" --> C{"Alias in settings<br/>matches a filename token?"}
    C -- yes --> SC["Scope = funds starting with the alias prefix"]
    C -- no --> D{"GP name appears<br/>in the filename?"}
    D -- yes --> SD["Scope = that GP's funds"]
    D -- no --> E{"Claude picks a fund family<br/>from your fund list?"}
    E -- yes --> SE["Scope = that family"]
    E -- no --> F{"Filename acronym<br/>matches fund initials?<br/><small>ASDLF → Ares Senior Direct Lending Fund</small>"}
    F -- yes --> SF["Scope = matching funds"]
    F -- no --> X["Skip document<br/><small>retried once at end of batch</small>"]

    classDef ok fill:#f0fdfa,stroke:#5eead4,color:#134e4a
    classDef bad fill:#fef2f2,stroke:#fca5a5,color:#7f1d1d
    class SA,SB,SC,SD,SE,SF ok
    class X bad
```

---

## 6. Matching

`matching/assets.py` decides which fund; `matching/funds.py` and
`matching/holdings.py` do the name matching.

### 6a. Which fund?

```mermaid
flowchart TB
    I(["Extracted item<br/><small>company name, fund name?, date, text</small>"]) --> P{"Document pinned<br/>to one fund?"}
    P -- yes --> IN["Match holding inside that fund"]
    P -- no --> N{"Item names<br/>a fund?"}
    N -- yes --> FM["Resolve fund name<br/><small>cache → exact (ignoring L.P./LLC) →<br/>manager shortcut ('Fund V') → Claude</small>"]
    FM -- found --> IN
    FM -- "not in your DB" --> NM1["no_match<br/><small>fund name kept for review</small>"]
    N -- no --> FN{"Filename names<br/>one fund?"}
    FN -- yes --> TRY["Try inside that fund"]
    TRY -- "not found" --> ALL
    TRY -- found --> OK
    FN -- no --> ALL["Search all in-scope funds<br/><small>best fuzzy match, then one Claude call</small>"]
    IN --> H["Holding cascade (6b)"]
    H -- found --> OK["Matched row<br/><small>ASSET_GUID + HOLDING_GUID</small>"]
    H -- "not found" --> NM2["no_match<br/><small>keeps the fund so you can see it</small>"]
    ALL -- found --> OK
    ALL -- "not found" --> NM3["no_match"]

    classDef ok fill:#ecfdf5,stroke:#6ee7b7,color:#064e3b
    classDef bad fill:#fef2f2,stroke:#fca5a5,color:#7f1d1d
    class OK ok
    class NM1,NM2,NM3 bad
```

A company the letter places in Fund IV is never matched to a same-named company
in another fund.

### 6b. Which holding? (inside the chosen fund)

```mermaid
flowchart TB
    N(["Extracted company name"]) --> C{"In cache?<br/><small>output/cache/name_mapping.json<br/>keyed by (name, fund)</small>"}
    C -- hit --> R["Match (cached)"]
    C -- miss --> E{"Exact after removing<br/>Inc / LLC / Ltd / Holdings…?"}
    E -- yes --> R2["Match (exact)"]
    E -- no --> FZ{"Fuzzy<br/>token-sort ratio ≥ 86?"}
    FZ -- yes --> R3["Match (fuzzy)"]
    FZ -- no --> CL{"Claude: same company?<br/><small>rebrand, subsidiary, DBA ·<br/>240s ceiling</small>"}
    CL -- yes --> R4["Match (claude)"]
    CL -- no --> NM["no_match<br/><small>not cached: retried on later runs</small>"]
    R2 -.->|"saved to cache"| C
    R3 -.-> C
    R4 -.-> C

    classDef ok fill:#ecfdf5,stroke:#6ee7b7,color:#064e3b
    classDef ai fill:#faf5ff,stroke:#d8b4fe,color:#581c87
    classDef bad fill:#fef2f2,stroke:#fca5a5,color:#7f1d1d
    class R,R2,R3,R4 ok
    class CL ai
    class NM bad
```

The date is snapped to the nearest `VALUATION_DATE` that fund holds (`VALUATION_DATE_MATCHED`).

---

## 7. Consolidate, fundamentals, sentiment

```mermaid
flowchart LR
    CR["Commentary rows"] --> M["Merge table rows onto<br/>commentary rows<br/><small>same fund, holding, date</small>"]
    TR["Table rows"] --> M
    M --> G["Group by (fund, holding, date)<br/><small>overlapping commentary merged by Claude ·<br/>holding status by vote</small>"]
    G --> FU["Fundamentals<br/><small>Claude lifts raw figures →<br/>verbatim check → Python ratios</small>"]
    FU --> SE["Sentiment<br/><small>1–5 + reason</small>"]
    SE --> OUT["…_results_consolidated.csv"]
```

**Fundamentals.** The model only copies figures that appear in the company's
table data or commentary. A figure that can't be found verbatim in the source
is dropped. Margin, growth, leverage and EV relationships are computed in
Python, so a derived cell is either correct or empty.

---

## 8. Combine

`postprocess/combine.py`, run from the **Combine** page or `gp-notes combine`.

```mermaid
flowchart TB
    A["All output/runs/*_results_consolidated.csv"] --> B["Keep the latest run of each document<br/><small>re-running a PDF replaces its rows</small>"]
    B --> C["Merge the same holding-quarter across documents<br/><small>strongest sentiment wins · commentaries joined ·<br/>source filenames listed · unmatched rows untouched</small>"]
    C --> D["Validation<br/><small>VALIDATION_STATUS: MOIC / IRR / date ranges</small>"]
    D --> E["output/combined_results.csv + .xlsx"]
    D -.->|"if enabled"| F[("Results database table")]
```

---

## 9. Web app: how a job runs

```mermaid
sequenceDiagram
    autonumber
    participant U as Browser
    participant B as FastAPI backend
    participant J as Job worker (1 at a time)
    participant P as gp_notes Pipeline
    U->>B: POST /api/runs {documents, mode, parser, models}
    B->>J: queue job, write output/jobs/{id}/job.json
    B-->>U: job id
    U->>B: GET /api/stream/job/{id} (SSE)
    J->>P: run_batch(documents)
    loop each stage
        P->>P: update status.json (stage, progress)
        B-->>U: status / log events
    end
    P-->>J: results (rows, output files)
    J->>B: job done
    B-->>U: final event → UI shows results link
```

The pipeline loads holdings once and reuses them across jobs. Saving Settings
resets it, so the next job picks up the new configuration.

---

## 10. Configuration and secrets

```mermaid
flowchart LR
    subgraph ui["Settings page / editor"]
        K["API keys &<br/>database URLs"]
        O["Everything else"]
    end
    K -->|"written to"| ENV[(".env<br/><small>never shown again,<br/>masked preview only</small>")]
    O -->|"written to"| YAML[("config/settings.yaml<br/><small>secret fields hold<br/>${ENV_VAR} references</small>")]
    ENV --> LOAD["gp_notes.settings.load_settings()<br/><small>expands ${VAR} at load</small>"]
    YAML --> LOAD
    LOAD --> RUN["Pipeline · CLI · web app"]
```

---

## 11. Module reference

| Module | Responsibility |
|---|---|
| `gp_notes/cli.py` | `gp-notes` commands: check, fetch, list, run, combine, logs, serve |
| `gp_notes/settings.py` | Loads `config/settings.yaml` + `.env`, expands `${VAR}` |
| `gp_notes/config.py` | Engine constants: models, thresholds, parser defaults |
| `gp_notes/pipeline.py` | Orchestrates one document or a batch; writes outputs and run logs |
| `gp_notes/status.py` | Stage-by-stage progress file read by the web app |
| `gp_notes/sources/base.py` | `SourceDocument`, `DocumentSource` contract, download manifest |
| `gp_notes/sources/factset.py` | FactSet REST connector: auth, search, pagination, download |
| `gp_notes/sources/local.py` | Local or network folder source |
| `gp_notes/holdings/base.py` | Holdings contract (5 required columns) and validation |
| `gp_notes/holdings/sql.py` | Any SQLAlchemy database |
| `gp_notes/holdings/csv_file.py` | CSV / Excel holdings |
| `gp_notes/storage/base.py` | Object-store contract; mirrors `data/` and `output/` to the cloud |
| `gp_notes/storage/azure.py`, `s3.py` | Azure Blob Storage and Amazon S3 backends |
| `gp_notes/parsing/parser.py` | PDF → markdown with caching; `llamaparse.py`, `watermark.py` |
| `gp_notes/extraction/section_router.py` | Labels sections; drops LP-statement sections |
| `gp_notes/extraction/commentary.py` | Commentary extraction (dual pass, Batch API) |
| `gp_notes/extraction/tables.py` | Table extraction with row-count guard |
| `gp_notes/extraction/fundamentals.py` | Normalized financials grid + ownership % |
| `gp_notes/extraction/dates.py` | Report-period detection |
| `gp_notes/extraction/invariants.py`, `unit_scale.py` | Numeric parsing, verbatim checks, unit scale |
| `gp_notes/matching/scope.py` | Which funds a document covers |
| `gp_notes/matching/funds.py` | Fund-name matching + cache |
| `gp_notes/matching/holdings.py` | Company-name matching + cache, date snapping |
| `gp_notes/matching/assets.py` | Per-item strategy (fund first, then holding) |
| `gp_notes/postprocess/consolidate.py` | Merge tables onto commentary; one row per holding-quarter |
| `gp_notes/postprocess/sentiment.py` | 1–5 sentiment scoring |
| `gp_notes/postprocess/combine.py` | Combine documents into the deliverable |
| `gp_notes/postprocess/validation.py` | `VALIDATION_STATUS` checks |
| `gp_notes/output/` | Display schema, CSV/XLSX/DB writers, run logs |
| `gp_notes/llm/` | Claude helpers: Batch API polling, prompt caching, response parsing |
| `app/backend/` | FastAPI: jobs, live streaming, settings/secrets API |
| `app/frontend/` | React UI |
