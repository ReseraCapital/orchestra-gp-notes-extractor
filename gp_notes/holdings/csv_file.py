"""Holdings from a CSV or Excel file. Useful for trials and tests.

    holdings:
      type: csv
      csv:
        path: data/holdings.csv
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from gp_notes.holdings.base import HoldingsRepository


class CsvHoldingsRepository(HoldingsRepository):
    def __init__(self, client: str, path: str | Path, column_map: dict | None = None):
        super().__init__(client, column_map)
        self.path = Path(path)

    def _fetch(self) -> pd.DataFrame:
        if not self.path.exists():
            raise FileNotFoundError(f"Holdings file not found: {self.path}")
        if self.path.suffix.lower() in (".xlsx", ".xls"):
            return pd.read_excel(self.path, dtype=str)
        return pd.read_csv(self.path, dtype=str)
