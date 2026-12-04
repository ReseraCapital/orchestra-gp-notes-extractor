"""Holdings from any SQL database supported by SQLAlchemy.

Configure in settings.yaml:

    holdings:
      type: sql
      sql:
        url: ${HOLDINGS_DB_URL}      # e.g. mssql+pyodbc://..., postgresql+psycopg://...
        query: |
          SELECT fund_id AS ASSET_GUID, fund_name AS ASSET,
                 position_id AS HOLDING_GUID, company_name AS HOLDING,
                 as_of_date AS VALUATION_DATE
          FROM portfolio.holdings

Install the driver for your database (e.g. `pip install pyodbc`, `psycopg`,
`snowflake-sqlalchemy`, `oracledb`). See docs/holdings_database.md.
"""

from __future__ import annotations

import pandas as pd
from sqlalchemy import create_engine, text

from gp_notes.holdings.base import HoldingsRepository


class SqlHoldingsRepository(HoldingsRepository):
    def __init__(self, client: str, url: str, query: str,
                 column_map: dict | None = None, connect_args: dict | None = None):
        super().__init__(client, column_map)
        if not url:
            raise ValueError("holdings.sql.url is empty — set it (usually via ${HOLDINGS_DB_URL}).")
        if not query:
            raise ValueError("holdings.sql.query is empty — provide the SELECT that returns holdings.")
        self.engine = create_engine(url, connect_args=connect_args or {}, pool_pre_ping=True)
        self.query = query

    def _fetch(self) -> pd.DataFrame:
        with self.engine.connect() as conn:
            df = pd.read_sql(text(self.query), conn)
        print(f"Loaded {len(df)} holdings rows from the holdings database")
        return df
