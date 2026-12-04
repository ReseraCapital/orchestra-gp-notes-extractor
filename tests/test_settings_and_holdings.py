"""Settings loading and the holdings contract."""

import textwrap

import pandas as pd
import pytest

from gp_notes.holdings import build_holdings_repository, normalize_holdings
from gp_notes.settings import load_settings


def _write_settings(tmp_path, body: str):
    path = tmp_path / "settings.yaml"
    path.write_text(textwrap.dedent(body))
    return path


def test_env_vars_are_expanded(tmp_path, monkeypatch):
    monkeypatch.setenv("TEST_DB_URL", "sqlite:///x.db")
    path = _write_settings(tmp_path, """
        client: {name: acme}
        holdings:
          type: sql
          sql: {url: "${TEST_DB_URL}", query: "SELECT 1"}
        output:
          database: {enabled: false, url: "${MISSING_VAR:-fallback}"}
    """)
    s = load_settings(path)
    assert s.client == "acme"
    assert s.holdings.sql["url"] == "sqlite:///x.db"
    assert s.output.database.url == "fallback"


def test_missing_settings_file_has_helpful_error(tmp_path):
    with pytest.raises(FileNotFoundError, match="settings.example.yaml"):
        load_settings(tmp_path / "nope.yaml")


def test_normalize_applies_column_map_and_defaults():
    raw = pd.DataFrame({
        "fund_id": ["F1", "F1"], "fund_name": ["Example Partners IV, L.P."] * 2,
        "pos_id": ["H1", "H2"], "company": [" Acme Inc ", None],
        "as_of": ["2026-06-30", "2026-06-30T00:00:00"],
    })
    df = normalize_holdings(raw, "acme", {"fund_id": "ASSET_GUID", "fund_name": "ASSET",
                                          "pos_id": "HOLDING_GUID", "company": "HOLDING",
                                          "as_of": "VALUATION_DATE"})
    assert list(df.columns[:5]) == ["ASSET_GUID", "ASSET", "HOLDING_GUID", "HOLDING", "VALUATION_DATE"]
    assert df["SOURCE_TABLE"].unique().tolist() == ["acme"]
    assert df.loc[0, "HOLDING"] == "Acme Inc"
    assert pd.isna(df.loc[1, "HOLDING"])
    assert set(df["VALUATION_DATE"]) == {"2026-06-30"}


def test_normalize_reports_missing_columns():
    with pytest.raises(ValueError, match="HOLDING_GUID"):
        normalize_holdings(pd.DataFrame({"ASSET_GUID": [1], "ASSET": ["x"], "HOLDING": ["y"],
                                         "VALUATION_DATE": ["2026-03-31"]}), "c")


def test_sql_repository_against_sqlite(tmp_path):
    db = tmp_path / "h.db"
    from sqlalchemy import create_engine
    pd.DataFrame({"fid": ["F1"], "fname": ["Example IV"], "hid": ["H1"],
                  "hname": ["Acme"], "dt": ["2026-06-30"]}).to_sql(
        "holdings", create_engine(f"sqlite:///{db}"), index=False)
    path = _write_settings(tmp_path, f"""
        client: {{name: acme}}
        holdings:
          type: sql
          sql:
            url: sqlite:///{db}
            query: |
              SELECT fid AS ASSET_GUID, fname AS ASSET, hid AS HOLDING_GUID,
                     hname AS HOLDING, dt AS VALUATION_DATE FROM holdings
    """)
    df = build_holdings_repository(load_settings(path)).load()
    assert df.to_dict("records")[0]["HOLDING"] == "Acme"
