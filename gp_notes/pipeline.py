"""End-to-end orchestration for one GP letter (or a batch of them).

    settings = load_settings()
    pipe = Pipeline(settings)
    pipe.setup()                          # loads holdings once
    result = pipe.run_document(doc)       # doc: SourceDocument (fetched PDF)

Stages for one document (each shows up in the web app's progress stepper):

    fetch            PDF from FactSet / local folder (skipped if already cached)
    parse            PDF -> markdown (LlamaParse or Docling; cached beside the PDF)
    -- scope --      narrow holdings to this document's fund(s)
    extract_*        commentary and tables, concurrently (Claude Batch API)
    match_*          each extracted item -> fund + holding
    consolidate      one row per (fund, holding, valuation date)
    fundamentals     normalized financials grid + fund ownership %
    sentiment        1-5 score + reason (commentary runs only)
    write            CSV / XLSX / optional database table, plus a run log

Modes: "commentary", "tables", or "both" (default).
"""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from gp_notes import config
from gp_notes.extraction.commentary import extract_all_holdings
from gp_notes.extraction.dates import gather_date_evidence, report_date as detect_report_date
from gp_notes.extraction.fundamentals import extract_fundamentals
from gp_notes.extraction.tables import extract_all_tables
from gp_notes.holdings import HoldingsRepository, build_holdings_repository
from gp_notes.matching import holdings as holding_matcher
from gp_notes.matching.assets import AssetMatcher
from gp_notes.matching.funds import FundMatcher
from gp_notes.matching.scope import FundScopeResolver
from gp_notes.output.formatting import format_for_output
from gp_notes.output.run_log import generate_batch_id, write_run_log
from gp_notes.output.writers import write_csv, write_database, write_xlsx
from gp_notes.parsing.parser import parse_pdf
from gp_notes.postprocess.consolidate import consolidate_results, merge_table_into_commentary
from gp_notes.postprocess.sentiment import score_sentiment
from gp_notes.settings import Settings
from gp_notes.sources import DocumentSource, SourceDocument
from gp_notes.status import Stage, StatusWriter
from gp_notes.storage import build_mirror

MODES = ("commentary", "tables", "both")


@dataclass
class RunOptions:
    """Per-run overrides. Anything left None falls back to settings, then config."""
    mode: str | None = None
    parser: str | None = None
    llamaparse_tier: str | None = None
    extraction_model: str | None = None
    matching_model: str | None = None
    write_database: bool | None = None


@dataclass
class RunResult:
    filename: str
    status: str                                   # "ok" | "skipped" | "failed"
    rows: int = 0
    outputs: dict = field(default_factory=dict)   # {"raw": path, "consolidated": path, ...}
    message: str = ""
    consolidated: pd.DataFrame | None = None


class Pipeline:
    def __init__(self, settings: Settings, holdings: HoldingsRepository | None = None,
                 source: DocumentSource | None = None, status: StatusWriter | None = None):
        self.settings = settings
        self.holdings_repo = holdings
        self.source = source
        self.status = status or StatusWriter(settings.output_dir / "pipeline_status.json")
        self.all_holdings: pd.DataFrame | None = None
        self.batch_id: str | None = None
        self.mirror = build_mirror(settings)   # no-op unless cloud storage is configured

    # ── setup ────────────────────────────────────────────────────────────────
    def setup(self, all_holdings: pd.DataFrame | None = None) -> "Pipeline":
        """Load reference holdings (or reuse a frame loaded elsewhere)."""
        if all_holdings is None:
            repo = self.holdings_repo or build_holdings_repository(self.settings)
            self.holdings_repo = repo
            all_holdings = repo.load()
        self.all_holdings = all_holdings
        print(f"Holdings: {len(all_holdings)} rows across "
              f"{all_holdings['ASSET_GUID'].nunique()} fund(s)")

        cache = self.settings.cache_dir
        # Matching caches are shared through cloud storage, so every machine
        # benefits from matches (paid Claude calls) learned anywhere.
        for name in ("name_mapping.json", "fund_mapping.json"):
            self.mirror.pull(cache / name)
        holding_matcher.set_mapping_path(cache / "name_mapping.json")
        self.fund_matcher = FundMatcher(cache / "fund_mapping.json")
        self.scope_resolver = FundScopeResolver(
            all_holdings, aliases=self.settings.pipeline.asset_prefix_aliases,
            fund_matcher=self.fund_matcher)
        return self

    def _options(self, opts: RunOptions | None) -> RunOptions:
        p = self.settings.pipeline
        o = opts or RunOptions()
        mode = (o.mode or p.mode or "both").lower()
        if mode not in MODES:
            raise ValueError(f"Unknown mode {mode!r}; expected one of {MODES}")
        for m in (o.extraction_model, o.matching_model):
            if m and m not in config.ALLOWED_MODELS:
                raise ValueError(f"Model {m!r} is not in config.ALLOWED_MODELS")
        return RunOptions(
            mode=mode,
            parser=o.parser or p.parser,
            llamaparse_tier=o.llamaparse_tier or p.llamaparse_tier,
            extraction_model=o.extraction_model or p.extraction_model,
            matching_model=o.matching_model or p.matching_model,
            write_database=self.settings.output.database.enabled
            if o.write_database is None else o.write_database,
        )

    # ── batch ────────────────────────────────────────────────────────────────
    def run_batch(self, docs: list[SourceDocument], opts: RunOptions | None = None) -> list[RunResult]:
        """Run every document; documents whose fund can't be identified get a second pass
        after the rest (a prefix learned from a later file can resolve an earlier one)."""
        self.batch_id = generate_batch_id()
        self.status.start_batch(len(docs))
        results: list[RunResult] = []
        skipped: list[SourceDocument] = []
        for i, doc in enumerate(docs, 1):
            print(f"\n{'=' * 60}\n[{i}/{len(docs)}] {doc.filename}\n{'=' * 60}")
            self.status.set_batch_pdf(i, doc.filename)
            res = self.run_document(doc, opts)
            (skipped.append(doc) if res.status == "skipped" else results.append(res))
            self._record_batch(res)

        if skipped:
            print(f"\nRetry pass: {len(skipped)} document(s) with no fund scope")
            self.scope_resolver.retry_unresolved()
            for doc in skipped:
                res = self.run_document(doc, opts)
                results.append(res)
                self._record_batch(res)

        ok = sum(r.status == "ok" for r in results)
        print(f"\nBatch complete: {ok} ok, "
              f"{sum(r.status == 'skipped' for r in results)} skipped, "
              f"{sum(r.status == 'failed' for r in results)} failed, "
              f"{sum(r.rows for r in results)} rows")
        self.status.finish()
        return results

    def _record_batch(self, res: RunResult) -> None:
        if res.status == "ok":
            self.status.complete_batch_pdf(res.filename, res.rows)
        elif res.status == "skipped":
            self.status.skip_batch_pdf(res.filename, res.message)
        else:
            self.status.fail_batch_pdf(res.filename, res.message)

    # ── one document ─────────────────────────────────────────────────────────
    def run_document(self, doc: SourceDocument, opts: RunOptions | None = None) -> RunResult:
        """Process one document. Never raises: failures come back as RunResult(status="failed")."""
        if self.all_holdings is None:
            raise RuntimeError("Call Pipeline.setup() before running documents")
        o = self._options(opts)
        try:
            return self._run(doc, o)
        except Exception as e:
            import traceback
            traceback.print_exc()
            self.status.set_error(str(e))
            return RunResult(doc.filename, "failed", message=str(e))

    def _run(self, doc: SourceDocument, o: RunOptions) -> RunResult:
        t0 = time.time()
        timings: dict[str, float] = {}
        do_commentary = o.mode in ("commentary", "both")
        do_tables = o.mode in ("tables", "both")

        self.status.start_run(doc.filename, mode=o.mode)
        self.status.set_models({"extraction": o.extraction_model or config.CLAUDE_MODEL,
                                "matching": o.matching_model or config.CLAUDE_MODEL_CHEAP,
                                "parser": o.parser or config.DEFAULT_PDF_PARSER})
        if not do_commentary:
            for s in (Stage.EXTRACT_COMMENTARY, Stage.MATCH_COMMENTARY):
                self.status.skip_stage(s)
            self.status.skip_stage(Stage.SENTIMENT, "no commentary in this run")
        if not do_tables:
            for s in (Stage.EXTRACT_TABLES, Stage.MATCH_TABLES):
                self.status.skip_stage(s)

        # Scope first: no point paying for a parse when no fund can be identified.
        scope = self.scope_resolver.resolve(doc)
        if scope is None or scope.holdings.empty:
            msg = "could not identify the fund(s) this document covers"
            print(f"  SKIPPED: {msg}")
            self._skip_remaining("no fund scope")
            self.status.finish()
            return RunResult(doc.filename, "skipped", message=msg)
        print(f"  Scope: {len(scope.holdings)} holding rows across "
              f"{scope.holdings['ASSET_GUID'].nunique()} fund(s) ({scope.how})")

        # Fetch + parse.
        with self.status.stage(Stage.FETCH):
            pdf_path = self._ensure_local_pdf(doc)
        with self.status.stage(Stage.PARSE):
            t = time.time()
            document_text = parse_pdf(pdf_path, parser=o.parser, tier=o.llamaparse_tier, mirror=self.mirror)
            timings["parse"] = round(time.time() - t, 1)

        period = detect_report_date(doc.filename, document_text, doc.report_date)
        evidence = gather_date_evidence(doc.filename, document_text)
        extraction_text = self._route_sections(document_text) if config.SECTION_ROUTING_ENABLED else document_text

        # Extract.
        t = time.time()
        commentary_items, table_items, table_invariants, failed = self._extract(
            extraction_text, scope, period, evidence, o, do_commentary, do_tables)
        timings["extraction"] = round(time.time() - t, 1)

        # Match.
        t = time.time()
        matcher = AssetMatcher(scope, self.fund_matcher, doc.filename,
                               client=self.settings.client, model=o.matching_model)
        commentary_rows, table_rows = self._match(matcher, commentary_items, table_items,
                                                  do_commentary, do_tables)
        rows = merge_table_into_commentary(commentary_rows, table_rows)
        timings["matching"] = round(time.time() - t, 1)

        stem = self._output_stem(doc.filename)
        outputs: dict[str, str] = {}
        if not rows:
            print("  No results extracted.")
            self._skip_remaining("no results")
            self._log(doc, o, stem, scope, period, evidence, timings, failed, table_invariants,
                      raw=0, consolidated=None, t0=t0)
            self.status.finish()
            return RunResult(doc.filename, "ok", rows=0, message="no results")

        raw_df = pd.DataFrame(rows)
        outputs["raw"] = str(write_csv(raw_df, self.settings.runs_dir / f"{stem}_results.csv"))

        with self.status.stage(Stage.CONSOLIDATE):
            t = time.time()
            consolidated = consolidate_results(raw_df)
            timings["consolidation"] = round(time.time() - t, 1)

        if self._has_text(consolidated, "TABLE_DATA") or self._has_text(consolidated, "COMMENTARY"):
            with self.status.stage(Stage.FUNDAMENTALS) as st:
                t = time.time()
                consolidated = extract_fundamentals(consolidated, progress=st, model=o.extraction_model)
                timings["fundamentals"] = round(time.time() - t, 1)
        else:
            self.status.skip_stage(Stage.FUNDAMENTALS, "no table data or commentary")

        if do_commentary:
            with self.status.stage(Stage.SENTIMENT) as st:
                t = time.time()
                consolidated = score_sentiment(consolidated, progress=st, model=o.extraction_model)
                timings["sentiment"] = round(time.time() - t, 1)

        with self.status.stage(Stage.WRITE):
            display = format_for_output(consolidated)
            path = self.settings.runs_dir / f"{stem}_results_consolidated.csv"
            outputs["consolidated"] = str(write_csv(display, path))
            if self.settings.output.write_xlsx and (x := write_xlsx(display, path.with_suffix(".xlsx"))):
                outputs["xlsx"] = str(x)
            if o.write_database:
                write_database(display, self.settings.output.database)
                outputs["database"] = self.settings.output.database.table

        self._log(doc, o, stem, scope, period, evidence, timings, failed, table_invariants,
                  raw=len(raw_df), consolidated=consolidated, t0=t0, outputs=outputs)
        self.status.finish()
        print(f"  Done: {len(consolidated)} consolidated rows in {time.time() - t0:.0f}s")
        return RunResult(doc.filename, "ok", rows=len(consolidated), outputs=outputs,
                         consolidated=display)

    # ── stage helpers ────────────────────────────────────────────────────────
    def _ensure_local_pdf(self, doc: SourceDocument) -> Path:
        if doc.local_path and Path(doc.local_path).exists():
            self.status.skip_stage(Stage.FETCH, "already cached")
            return Path(doc.local_path)
        local = self.settings.pdf_dir / doc.filename
        if self.mirror.pull(local):
            print(f"  Pulled {doc.filename} from {self.mirror.describe()}")
            return local
        if self.source is None:
            raise FileNotFoundError(f"{doc.filename} is not cached locally and no source is configured")
        return self.source.fetch(doc)

    @staticmethod
    def _route_sections(document_text: str) -> str:
        """Drop confidently client-level sections (capital account statements etc.)."""
        try:
            from gp_notes.extraction.section_router import route_document
            routed = route_document(document_text)
            print(f"  Section routing: {routed['stats']}")
            return routed["commentary_text"]
        except Exception as e:
            print(f"  Section routing failed ({e}); using the full document")
            return document_text

    def _extract(self, text, scope, period, evidence, o, do_commentary, do_tables):
        holdings = scope.holdings["HOLDING"].dropna().unique().tolist()
        dates = sorted(scope.holdings["VALUATION_DATE"].dropna().astype(str).unique().tolist())
        funds = scope.fund_names if scope.manager else None
        common = dict(document_text=text, all_known_holdings=holdings, all_valuation_dates=dates,
                      manager=scope.manager, known_funds=funds, report_date=period,
                      date_evidence=evidence, model=o.extraction_model)
        out = {"commentary": ([], 0), "tables": ([], 0, {})}

        def progress(st):
            def cb(current, total, waiting=False, wait_seconds=0):
                if waiting:
                    st.update(0, note=f"waiting {wait_seconds}s for rate limit",
                              waiting=True, wait_seconds=wait_seconds)
                else:
                    st.update(current, total=total, label="chunks")
            return cb

        def commentary():
            with self.status.stage(Stage.EXTRACT_COMMENTARY) as st:
                out["commentary"] = extract_all_holdings(progress_callback=progress(st), **common)

        def tables():
            with self.status.stage(Stage.EXTRACT_TABLES) as st:
                out["tables"] = extract_all_tables(progress_callback=progress(st), **common)

        jobs = [f for f, on in ((commentary, do_commentary), (tables, do_tables)) if on]
        with ThreadPoolExecutor(max_workers=2) as ex:
            for fut in [ex.submit(j) for j in jobs]:
                fut.result()

        commentary_items, c_failed = out["commentary"]
        table_items, t_failed, invariants = out["tables"]
        for item in commentary_items:
            item["table_data"] = None          # tables belong to the table extractor
        for item in table_items:               # give table items the commentary schema
            item.setdefault("commentary", "")
            item.setdefault("holding_status", "unknown")
            title = (item.get("section_title") or "").strip()
            td = (item.get("table_data") or "").strip()
            if title and td and not td.startswith("#"):
                item["table_data"] = f"### {title}\n\n{td}"
        print(f"  Extracted {len(commentary_items)} commentary + {len(table_items)} table items")
        return commentary_items, table_items, invariants, {"commentary": c_failed, "table": t_failed}

    def _match(self, matcher, commentary_items, table_items, do_commentary, do_tables):
        def run(items, stage, kind):
            rows = []
            with self.status.stage(stage, total=len(items), label="items") as st:
                for i, item in enumerate(items, 1):
                    row = matcher.match(item)
                    rows.append(row)
                    self.status.add_result(row, kind=kind)
                    st.update(i, total=len(items), label="items")
            return rows

        with ThreadPoolExecutor(max_workers=2) as ex:
            fc = ex.submit(run, commentary_items, Stage.MATCH_COMMENTARY, "commentary") if do_commentary else None
            ft = ex.submit(run, table_items, Stage.MATCH_TABLES, "table") if do_tables else None
            return (fc.result() if fc else []), (ft.result() if ft else [])

    # ── bookkeeping ──────────────────────────────────────────────────────────
    @staticmethod
    def _has_text(df: pd.DataFrame, col: str) -> bool:
        return col in df.columns and (df[col].astype(str).str.strip() != "").any()

    @staticmethod
    def _output_stem(filename: str) -> str:
        safe = filename.replace(" ", "_").removesuffix(".pdf").removesuffix(".PDF")
        return f"{safe}_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"

    def _skip_remaining(self, reason: str) -> None:
        for s in Stage:
            if self.status.state["stages"][self.status._stage_index(s)]["status"] == "pending":
                self.status.skip_stage(s, reason)

    def _log(self, doc, o, stem, scope, period, evidence, timings, failed, invariants,
             raw, consolidated, t0, outputs=None) -> None:
        c = consolidated if consolidated is not None else pd.DataFrame()
        sentiment = {}
        if "SENTIMENT" in c.columns:
            sentiment = {str(int(k)): int(v) for k, v in
                         c["SENTIMENT"].dropna().value_counts().sort_index().items()}
        entry = {
            "pdf_filename": doc.filename,
            "doc_id": doc.doc_id,
            "source": doc.source,
            "client": self.settings.client,
            "batch_id": self.batch_id,
            "mode": o.mode,
            "models": {"extraction": o.extraction_model or config.CLAUDE_MODEL,
                       "matching": o.matching_model or config.CLAUDE_MODEL_CHEAP,
                       "parser": o.parser or config.DEFAULT_PDF_PARSER,
                       "tier": o.llamaparse_tier or config.DEFAULT_LLAMAPARSE_TIER},
            "scope": {"how": scope.how, "manager": scope.manager,
                      "funds": scope.holdings["ASSET_GUID"].nunique()},
            "report_date": period,
            "date_evidence": evidence,
            "raw_count": raw,
            "consolidated_count": len(c),
            "match_summary": c["MATCH_TYPE"].value_counts().to_dict() if "MATCH_TYPE" in c else {},
            "sentiment_summary": sentiment or None,
            "failed_batch_chunks": failed,
            "invariants": {"suspect_chunks": invariants.get("suspect", []),
                           "retried_chunks": invariants.get("retried", []),
                           "still_short_chunks": invariants.get("still_short", [])},
            "step_times": timings,
            "duration_seconds": round(time.time() - t0, 1),
            "outputs": outputs or {},
            "errors": self.status.state.get("errors", []),
        }
        log_path = write_run_log(self.settings.log_dir, entry)
        # Sidecar beside the CSVs so the web app can tell which modes ran for a PDF.
        sidecar = self.settings.runs_dir / f"{stem}_results_run.json"
        sidecar.parent.mkdir(parents=True, exist_ok=True)
        sidecar.write_text(json.dumps(entry, indent=2, default=str))
        self._push_outputs(stem, log_path)

    def _push_outputs(self, stem: str, log_path: Path) -> None:
        """Mirror this run's files and the matching caches to cloud storage (if configured)."""
        if not self.mirror.enabled:
            return
        files = [f for f in self.settings.runs_dir.iterdir() if f.name.startswith(f"{stem}_results")]
        files.append(log_path)
        files += [self.settings.cache_dir / "name_mapping.json", self.settings.cache_dir / "fund_mapping.json"]
        pushed = sum(self.mirror.push(f) for f in files if f.exists())
        print(f"  Stored {pushed} file(s) in {self.mirror.describe()}")
