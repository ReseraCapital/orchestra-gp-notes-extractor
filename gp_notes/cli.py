"""Command-line interface.

    gp-notes check                         verify settings, holdings DB and PDF source
    gp-notes fetch --since 2026-01-01      download new PDFs from the source
    gp-notes list                          show PDFs in the local cache
    gp-notes run --all                     process every cached PDF
    gp-notes run "Fund IV Q3 2026.pdf"     process specific PDFs
    gp-notes run --fetch --since 2026-07-01   fetch, then process what was fetched
    gp-notes combine                       merge per-PDF results into one deliverable
    gp-notes sync --down | --up            copy files to/from cloud storage (Azure / S3)
    gp-notes logs                          recent run logs
    gp-notes serve                         start the web app

Every command takes `--settings PATH` (default: config/settings.yaml).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from gp_notes import config
from gp_notes.settings import load_settings


def _source(settings):
    from gp_notes.sources import build_document_source
    return build_document_source(settings)


def cmd_check(args, settings) -> int:
    ok = True
    print(f"Settings: client={settings.client!r}, data={settings.data_dir}, output={settings.output_dir}")
    import os
    for key in ("ANTHROPIC_API_KEY",) + (("LLAMA_CLOUD_API_KEY",)
                                          if (settings.pipeline.parser or config.DEFAULT_PDF_PARSER) == "llamaparse"
                                          else ()):
        present = bool(os.getenv(key))
        ok &= present
        print(f"[{'ok' if present else 'MISSING'}] {key}")

    try:
        from gp_notes.holdings import build_holdings_repository
        df = build_holdings_repository(settings).load()
        print(f"[ok] holdings: {len(df)} rows, {df['ASSET_GUID'].nunique()} funds, "
              f"{df['HOLDING_GUID'].nunique()} holdings")
    except Exception as e:
        ok = False
        print(f"[FAIL] holdings: {e}")

    try:
        src = _source(settings)
        if hasattr(src, "test_connection"):
            info = src.test_connection()
            print(f"[ok] source ({settings.source.type}): {info['documents_on_first_page']} "
                  f"document(s) on the first page; e.g. {info['sample']}")
        else:
            print(f"[ok] source ({settings.source.type}): {len(src.list_documents())} document(s)")
    except Exception as e:
        ok = False
        print(f"[FAIL] source ({settings.source.type}): {e}")

    if (settings.storage.type or "local") != "local":
        try:
            from gp_notes.storage import build_store
            print(f"[ok] storage: {build_store(settings).test()}")
        except Exception as e:
            ok = False
            print(f"[FAIL] storage ({settings.storage.type}): {e}")
    else:
        print("[ok] storage: local disk only")

    if settings.output.database.enabled:
        try:
            from sqlalchemy import create_engine, text
            with create_engine(settings.output.database.url).connect() as conn:
                conn.execute(text("SELECT 1"))
            print(f"[ok] results database reachable (table {settings.output.database.table})")
        except Exception as e:
            ok = False
            print(f"[FAIL] results database: {e}")
    return 0 if ok else 1


def cmd_fetch(args, settings) -> int:
    src = _source(settings)
    docs = src.list_documents(since=args.since, until=args.until)
    if args.limit:
        docs = docs[: args.limit]
    failures = 0
    for doc in docs:
        try:
            src.fetch(doc, force=args.force)
        except Exception as e:
            failures += 1
            print(f"  FAILED {doc.filename}: {e}")
    print(f"Fetched {len(docs) - failures}/{len(docs)} document(s) into {settings.pdf_dir}")
    return 1 if failures else 0


def cmd_list(args, settings) -> int:
    from gp_notes.sources import list_cached_documents
    from gp_notes.storage import build_mirror
    mirror = build_mirror(settings)
    docs = list_cached_documents(settings.pdf_dir, mirror)
    for d in docs:
        extra = " | ".join(x for x in (d.fund_name, d.report_date) if x)
        where = f" ({d.metadata.get('stored')})" if mirror.enabled else ""
        print(f"{d.filename}{where}" + (f"   [{extra}]" if extra else ""))
    print(f"\n{len(docs)} PDF(s) in {settings.pdf_dir}" + (f" and {mirror.describe()}" if mirror.enabled else ""))
    return 0


def cmd_run(args, settings) -> int:
    from gp_notes.pipeline import Pipeline, RunOptions

    from gp_notes.sources import list_cached_documents
    src = _source(settings) if args.fetch else None
    if args.fetch:
        listed = src.list_documents(since=args.since, until=args.until)
        docs = []
        for d in listed:
            try:
                src.fetch(d)
                docs.append(d)
            except Exception as e:
                print(f"  FAILED to fetch {d.filename}: {e}")
    else:
        from gp_notes.storage import build_mirror
        cached = {d.filename: d for d in list_cached_documents(settings.pdf_dir, build_mirror(settings))}
        if args.all:
            docs = list(cached.values())
        else:
            missing = [f for f in args.files if f not in cached]
            if missing:
                print(f"Not in the local cache: {missing}. Run `gp-notes fetch` or check `gp-notes list`.")
                return 2
            docs = [cached[f] for f in args.files]
    if not docs:
        print("Nothing to run. Pass file names, --all, or --fetch.")
        return 2

    pipe = Pipeline(settings, source=src).setup()
    opts = RunOptions(mode=args.mode, parser=args.parser, llamaparse_tier=args.tier,
                      extraction_model=args.extraction_model, matching_model=args.matching_model,
                      write_database=False if args.no_db else None)
    results = pipe.run_batch(docs, opts)
    failed = [r for r in results if r.status == "failed"]
    for r in results:
        print(f"  {r.status:8s} {r.rows:5d} rows  {r.filename}  {r.message}")
    if args.combine:
        cmd_combine(argparse.Namespace(write_db=not args.no_db and settings.output.database.enabled), settings)
    return 1 if failed else 0


def cmd_combine(args, settings) -> int:
    from gp_notes.postprocess.combine import combine_and_write
    result = combine_and_write(settings, write_database=args.write_db)
    return 0 if result.get("output") else 1


def cmd_sync(args, settings) -> int:
    """Copy files between this machine and cloud storage."""
    from gp_notes.storage import build_mirror
    mirror = build_mirror(settings)
    if not mirror.enabled:
        print("Cloud storage is not configured (storage.type: local). Nothing to sync.")
        return 1
    total = 0
    for folder in (settings.data_dir, settings.output_dir):
        if args.up:
            n = mirror.sync_up(folder) if folder.exists() else 0
            print(f"  up    {n:5d}  {folder}")
        else:
            n = mirror.sync_down(folder)
            print(f"  down  {n:5d}  {folder}")
        total += n
    print(f"{'Uploaded' if args.up else 'Downloaded'} {total} file(s) {'to' if args.up else 'from'} {mirror.describe()}")
    return 0


def cmd_logs(args, settings) -> int:
    from gp_notes.output.run_log import list_run_logs
    for log in list_run_logs(settings.log_dir)[: args.n]:
        print(f"{log.get('timestamp', '')[:19]}  {log.get('mode', ''):10s} "
              f"raw={log.get('raw_count', 0):<4} rows={log.get('consolidated_count', 0):<4} "
              f"{log.get('duration_seconds', 0):>6}s  {log.get('pdf_filename')}")
    return 0


def cmd_serve(args, settings) -> int:
    import uvicorn
    # The web app lives in <repo>/app, beside the package; make it importable
    # no matter which directory the command is run from.
    if str(config.PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(config.PROJECT_ROOT))
    uvicorn.run("app.backend.main:app", host=args.host, port=args.port, reload=False)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="gp-notes", description="GP letter commentary & data extractor")
    p.add_argument("--settings", help="Path to settings.yaml (default: config/settings.yaml)")
    # Also accepted after the command (`gp-notes run --settings X`); SUPPRESS keeps the
    # subcommand from overwriting a value given before it.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--settings", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    sub = p.add_subparsers(dest="command", required=True)

    def command(name: str, help: str) -> argparse.ArgumentParser:
        return sub.add_parser(name, help=help, parents=[common])

    command("check", help="Verify configuration and connections")

    f = command("fetch", help="Download PDFs from the configured source")
    f.add_argument("--since", help="YYYY-MM-DD")
    f.add_argument("--until", help="YYYY-MM-DD")
    f.add_argument("--limit", type=int)
    f.add_argument("--force", action="store_true", help="Re-download files already cached")

    command("list", help="List PDFs in the local cache")

    r = command("run", help="Run the extraction pipeline")
    r.add_argument("files", nargs="*", help="Cached PDF file names")
    r.add_argument("--all", action="store_true", help="Run every cached PDF")
    r.add_argument("--fetch", action="store_true", help="Fetch from the source first, then run those")
    r.add_argument("--since", help="With --fetch: YYYY-MM-DD")
    r.add_argument("--until", help="With --fetch: YYYY-MM-DD")
    r.add_argument("--mode", choices=["commentary", "tables", "both"])
    r.add_argument("--parser", choices=["llamaparse", "docling"])
    r.add_argument("--tier", choices=list(config.ALLOWED_LLAMAPARSE_TIERS))
    r.add_argument("--extraction-model", choices=list(config.ALLOWED_MODELS))
    r.add_argument("--matching-model", choices=list(config.ALLOWED_MODELS))
    r.add_argument("--no-db", action="store_true", help="Skip the database write for this run")
    r.add_argument("--combine", action="store_true", help="Run `combine` afterwards")

    c = command("combine", help="Combine per-PDF results into combined_results.csv")
    c.add_argument("--write-db", action="store_true", help="Also write the combined table to the database")

    sy = command("sync", help="Copy PDFs, markdown and results to/from cloud storage")
    direction = sy.add_mutually_exclusive_group(required=True)
    direction.add_argument("--down", action="store_true", help="Download what's missing on this machine")
    direction.add_argument("--up", action="store_true", help="Upload what's missing in the cloud")

    lg = command("logs", help="Show recent run logs")
    lg.add_argument("-n", type=int, default=20)

    s = command("serve", help="Start the web app (API + UI)")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8765)
    return p


COMMANDS = {"check": cmd_check, "fetch": cmd_fetch, "list": cmd_list, "run": cmd_run,
            "combine": cmd_combine, "sync": cmd_sync, "logs": cmd_logs, "serve": cmd_serve}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "serve":
        # The web app starts without a settings file and walks the user through setup.
        if args.settings:
            import os
            os.environ["GP_NOTES_SETTINGS"] = str(Path(args.settings).resolve())
        return cmd_serve(args, None)
    settings = load_settings(Path(args.settings) if args.settings else None)
    return COMMANDS[args.command](args, settings)


if __name__ == "__main__":
    sys.exit(main())
