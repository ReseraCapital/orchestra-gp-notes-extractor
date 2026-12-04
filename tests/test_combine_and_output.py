"""Combine, display formatting and writers."""

import pandas as pd

from gp_notes.output.formatting import format_for_output, parse_from_output
from gp_notes.output.writers import write_database
from gp_notes.postprocess.combine import combine_results, merge_cross_pdf_holdings
from gp_notes.settings import DatabaseOutputSettings


def _row(pdf, holding, sentiment, commentary, asset="A4", date="2026-06-30"):
    return {"ASSET_GUID": asset, "HOLDING_GUID": holding, "VALUATION_DATE": date,
            "PDF_FILENAME": pdf, "SENTIMENT": sentiment, "SENTIMENT_REASON": f"r{sentiment}",
            "COMMENTARY": commentary, "MATCH_TYPE": "fuzzy"}


def test_format_roundtrip():
    df = pd.DataFrame([_row("a.pdf", "H1", 4, "x")])
    shown = format_for_output(df)
    assert "GP Clipped Commentary" in shown.columns and "COMMENTARY" not in shown.columns
    assert list(parse_from_output(shown).columns) != list(shown.columns)
    assert set(parse_from_output(shown).columns) == set(df.columns)


def test_cross_pdf_merge_picks_strongest_sentiment():
    df = pd.DataFrame([_row("a.pdf", "H1", 4, "Good"), _row("b.pdf", "H1", 1, "Bad"),
                       _row("a.pdf", None, 3, "Unmatched 1"), _row("a.pdf", None, 3, "Unmatched 2")])
    merged, groups = merge_cross_pdf_holdings(df)
    assert groups == 1
    h1 = merged[merged["HOLDING_GUID"] == "H1"].iloc[0]
    assert h1["SENTIMENT"] == 1 and h1["SENTIMENT_REASON"] == "r1"
    assert h1["COMMENTARY"] == "Good\n\nBad" and h1["PDF_FILENAME"] == "a.pdf | b.pdf"
    assert len(merged) == 3                              # unmatched rows untouched


def test_combine_keeps_latest_run_per_pdf_and_unmatched_rows(tmp_path):
    old = pd.DataFrame([_row("a.pdf", "H1", 2, "old")])
    new = pd.DataFrame([_row("a.pdf", "H1", 5, "new"), _row("a.pdf", None, 3, "u1"),
                        _row("a.pdf", None, 3, "u2")])
    format_for_output(old).to_csv(tmp_path / "a_20260101_000000_results_consolidated.csv", index=False)
    format_for_output(new).to_csv(tmp_path / "a_20260201_000000_results_consolidated.csv", index=False)
    df, stats = combine_results(tmp_path)
    assert stats["rows"] == 3
    assert "new" in df["GP Clipped Commentary"].tolist() and "old" not in df["GP Clipped Commentary"].tolist()
    assert "VALIDATION_STATUS" in df.columns


def test_write_database_sqlite(tmp_path):
    url = f"sqlite:///{tmp_path / 'out.db'}"
    df = format_for_output(pd.DataFrame([_row("a.pdf", "H1", 4, "x")]))
    n = write_database(df, DatabaseOutputSettings(enabled=True, url=url, table="RESULTS"))
    from sqlalchemy import create_engine
    back = pd.read_sql("SELECT * FROM RESULTS", create_engine(url))
    assert n == 1 and "GP_CLIPPED_COMMENTARY" in back.columns


def test_write_database_is_idempotent_per_pdf(tmp_path):
    """Per-run writes, a re-run, then the combined write (with an extra column) never duplicate rows."""
    from sqlalchemy import create_engine
    url = f"sqlite:///{tmp_path / 'out.db'}"
    db = DatabaseOutputSettings(enabled=True, url=url, table="RESULTS")
    a = format_for_output(pd.DataFrame([_row("a.pdf", "H1", 4, "x"), _row("a.pdf", "H2", 3, "y")]))
    b = format_for_output(pd.DataFrame([_row("b.pdf", "H1", 2, "z")]))
    write_database(a, db)
    write_database(b, db)
    write_database(a, db)                                   # re-run of a.pdf
    count = lambda: pd.read_sql("SELECT * FROM RESULTS", create_engine(url))
    assert len(count()) == 3

    combined = pd.concat([a, b], ignore_index=True)
    combined.loc[0, "PDF_FILENAME"] = "a.pdf | b.pdf"       # a cross-PDF merged row
    combined = combined.drop(index=2).reset_index(drop=True)
    combined["VALIDATION_STATUS"] = "ok"                    # column the table doesn't have yet
    write_database(combined, db)
    back = count()
    assert len(back) == 2 and set(back["VALIDATION_STATUS"]) == {"ok"}
