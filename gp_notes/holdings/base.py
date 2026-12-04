"""The holdings contract: what the pipeline needs from your database.

The pipeline matches every company it reads in a GP letter against a list of
known holdings. That list comes from a `HoldingsRepository`, which returns one
DataFrame with these columns:

    ASSET_GUID      unique id of the fund
    ASSET           fund name, e.g. "Example Capital Partners IV, L.P."
    HOLDING_GUID    unique id of the portfolio company position in that fund
    HOLDING         portfolio company name, e.g. "Acme Software, Inc."
    VALUATION_DATE  quarter-end date of the position (one row per date)

Optional columns:

    SOURCE_TABLE    a client / book label (filled with `client.name` if absent)
    ENTITY_GUID     id of the company across funds (carried into the output)

Implementations: `SqlHoldingsRepository` (any SQLAlchemy-supported database)
and `CsvHoldingsRepository` (a flat file, handy for testing).
"""

from __future__ import annotations

from abc import ABC, abstractmethod

import pandas as pd

REQUIRED_COLUMNS = ("ASSET_GUID", "ASSET", "HOLDING_GUID", "HOLDING", "VALUATION_DATE")
OPTIONAL_COLUMNS = ("SOURCE_TABLE", "ENTITY_GUID")


class HoldingsRepository(ABC):
    """Source of reference holdings. Subclass this to plug in a new backend."""

    def __init__(self, client: str, column_map: dict | None = None):
        self.client = client
        self.column_map = column_map or {}

    @abstractmethod
    def _fetch(self) -> pd.DataFrame:
        """Return the raw holdings rows (any column names)."""

    def load(self) -> pd.DataFrame:
        """Fetch, rename and validate holdings. Raises ValueError on a bad shape."""
        df = self._fetch()
        return normalize_holdings(df, self.client, self.column_map)


def normalize_holdings(df: pd.DataFrame, client: str, column_map: dict | None = None) -> pd.DataFrame:
    """Apply the column map, check required columns and fill defaults."""
    df = df.copy()
    if column_map:
        df = df.rename(columns=column_map)
    df.columns = [str(c).upper() for c in df.columns]

    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(
            f"Holdings data is missing required column(s) {missing}. "
            f"Got {list(df.columns)}. Map your column names with `holdings.columns` "
            f"in settings.yaml (see docs/holdings_database.md)."
        )

    if "SOURCE_TABLE" not in df.columns:
        df["SOURCE_TABLE"] = client
    for col in ("ASSET_GUID", "HOLDING_GUID", "ASSET", "HOLDING", "SOURCE_TABLE"):
        # Plain str/None (not pandas' nullable string dtype): the matcher
        # evaluates these in boolean context, where pd.NA raises.
        df[col] = df[col].map(lambda v: str(v).strip() if pd.notna(v) else None)
    df["VALUATION_DATE"] = (pd.to_datetime(df["VALUATION_DATE"], errors="coerce", format="mixed")
                            .dt.strftime("%Y-%m-%d"))

    keep = list(REQUIRED_COLUMNS) + [c for c in OPTIONAL_COLUMNS if c in df.columns]
    df = df[keep].dropna(subset=["ASSET_GUID", "ASSET"]).drop_duplicates()
    return df.reset_index(drop=True)
