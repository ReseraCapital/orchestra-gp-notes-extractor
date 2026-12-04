"""The whole pipeline on one document, with every paid call (parse, Claude) stubbed.

Checks the wiring: scope -> extract -> match -> merge -> consolidate ->
fundamentals -> sentiment -> outputs + run log + combine.
"""

import textwrap
from pathlib import Path

import pandas as pd
import pytest

from gp_notes import config
from gp_notes import pipeline as pipeline_module
from gp_notes.pipeline import Pipeline, RunOptions
from gp_notes.postprocess.combine import combine_results
from gp_notes.settings import load_settings
from gp_notes.sources import build_document_source

PDF_NAME = "Example Capital Partners Q2 2026 Letter.pdf"


@pytest.fixture
def settings(tmp_path):
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / PDF_NAME).write_bytes(b"%PDF-1.4\n")
    pd.DataFrame([
        ("A4", "Example Capital Partners IV, L.P.", "H1", "Acme Software, Inc.", "2026-06-30", "E1"),
        ("A4", "Example Capital Partners IV, L.P.", "H2", "Bolt Logistics LLC", "2026-06-30", "E2"),
    ], columns=["ASSET_GUID", "ASSET", "HOLDING_GUID", "HOLDING", "VALUATION_DATE", "ENTITY_GUID"]
    ).to_csv(tmp_path / "holdings.csv", index=False)
    (tmp_path / "settings.yaml").write_text(textwrap.dedent(f"""
        client: {{name: acme}}
        paths: {{data_dir: {tmp_path / 'data'}, output_dir: {tmp_path / 'out'}}}
        source: {{type: local, local: {{directory: {tmp_path / 'in'}}}}}
        holdings: {{type: csv, csv: {{path: {tmp_path / 'holdings.csv'}}}}}
        pipeline: {{mode: both, parser: docling}}
        output:
          write_xlsx: true
          database: {{enabled: true, url: "sqlite:///{tmp_path / 'results.db'}", table: RESULTS}}
    """))
    return load_settings(tmp_path / "settings.yaml")


@pytest.fixture
def stub_llm(monkeypatch):
    monkeypatch.setattr(config, "SECTION_ROUTING_ENABLED", False)
    monkeypatch.setattr(pipeline_module, "parse_pdf",
                        lambda path, parser=None, tier=None, mirror=None: "# Q2 2026\nAs of June 30, 2026 ...")

    def commentary(**kw):
        assert "Acme Software, Inc." in kw["all_known_holdings"]
        return [
            {"holding_name_extracted": "Acme Software", "fund_name_extracted": "Example Capital Partners IV",
             "valuation_date_extracted": "2026-06-30", "commentary": "Revenue grew 20% year over year.",
             "holding_status": "active", "confidence": 0.9},
            {"holding_name_extracted": "Zeta Unknown Co", "fund_name_extracted": "Example Capital Partners IV",
             "valuation_date_extracted": "2026-06-30", "commentary": "New platform acquisition."},
        ], 0

    def tables(**kw):
        return [{"holding_name_extracted": "Acme Software", "fund_name_extracted": "Example Capital Partners IV",
                 "valuation_date_extracted": "2026-06-30", "section_title": "Portfolio Summary",
                 "table_data": "| Company | EBITDA |\n|---|---|\n| Acme | 12.0 |"}], 0, {}

    def fundamentals(df, progress=None, model=None):
        return df.assign(FUNDAMENTALS="| Metric | Q2 |", FUND_OWNERSHIP_PCT="")

    def sentiment(df, progress=None, model=None):
        return df.assign(SENTIMENT=4, SENTIMENT_REASON="Strong growth.")

    monkeypatch.setattr(pipeline_module, "extract_all_holdings", commentary)
    monkeypatch.setattr(pipeline_module, "extract_all_tables", tables)
    monkeypatch.setattr(pipeline_module, "extract_fundamentals", fundamentals)
    monkeypatch.setattr(pipeline_module, "score_sentiment", sentiment)


def test_single_document_end_to_end(settings, stub_llm):
    source = build_document_source(settings)
    doc = source.list_documents()[0]
    source.fetch(doc)

    pipe = Pipeline(settings, source=source).setup()
    result = pipe.run_document(doc, RunOptions())
    assert result.status == "ok", result.message

    out = pd.read_csv(result.outputs["consolidated"])
    acme = out[out["HOLDING"] == "Acme Software, Inc."].iloc[0]
    assert acme["ASSET_GUID"] == "A4" and acme["ENTITY_GUID"] == "E1"
    assert "Revenue grew" in acme["GP Clipped Commentary"]
    assert "Portfolio Summary" in acme["Table Data"]           # table merged onto commentary row
    assert acme["Sentiment"] == 4
    unmatched = out[out["HOLDING_NAME_EXTRACTED"] == "Zeta Unknown Co"].iloc[0]
    assert unmatched["MATCH_TYPE"] == "no_match" and unmatched["ASSET_GUID"] == "A4"

    assert Path(result.outputs["consolidated"]).parent == settings.runs_dir
    assert result.outputs.get("xlsx") and result.outputs.get("database") == "RESULTS"
    assert list(settings.log_dir.glob("*.json"))

    combined, stats = combine_results(settings.runs_dir)
    assert stats["rows"] == len(out)


def test_unscopable_document_is_skipped(settings, stub_llm):
    from gp_notes.sources import SourceDocument
    pipe = Pipeline(settings).setup()
    result = pipe.run_document(SourceDocument("x", "unrelated memo.pdf"), RunOptions())
    assert result.status == "skipped"
