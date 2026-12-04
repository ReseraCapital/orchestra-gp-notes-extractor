"""Reference holdings (funds and portfolio companies) from the client database."""

from gp_notes.holdings.base import (
    OPTIONAL_COLUMNS,
    REQUIRED_COLUMNS,
    HoldingsRepository,
    normalize_holdings,
)


def build_holdings_repository(settings) -> HoldingsRepository:
    """Create the repository configured under `holdings:` in settings.yaml."""
    h = settings.holdings
    kind = (h.type or "").lower()
    if kind == "sql":
        from gp_notes.holdings.sql import SqlHoldingsRepository
        return SqlHoldingsRepository(
            client=settings.client,
            url=h.sql.get("url", ""),
            query=h.sql.get("query", ""),
            column_map=h.columns,
            connect_args=h.sql.get("connect_args"),
        )
    if kind == "csv":
        from gp_notes.holdings.csv_file import CsvHoldingsRepository
        return CsvHoldingsRepository(settings.client, h.csv.get("path", ""), column_map=h.columns)
    raise ValueError(f"Unknown holdings.type {h.type!r} (expected 'sql' or 'csv')")


__all__ = [
    "HoldingsRepository",
    "REQUIRED_COLUMNS",
    "OPTIONAL_COLUMNS",
    "normalize_holdings",
    "build_holdings_repository",
]
