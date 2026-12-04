"""Match one extracted item (a company mention) to a fund + holding.

Strategy, in order:
  0. Document pinned to one fund (from the source)  -> match the holding inside it.
  1. Item names a fund (`fund_name_extracted`)       -> resolve the fund, then match the
     holding ONLY inside it. Not found there -> `no_match`, but keep the fund, so the
     same company name under an unrelated fund can never win.
  2. No fund on the item, but the filename names one -> try inside that fund (soft hint).
  3. No fund context at all -> fuzzy across every fund in scope, then one Claude call
     over the whole in-scope holdings list.

Every path returns a row (unmatched rows keep their commentary for review).
"""

from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd

from gp_notes.matching.funds import FundMatcher
from gp_notes.matching.holdings import _claude_match_with_timeout, match_holding, match_valuation_date
from gp_notes.matching.scope import Scope, fund_hint_from_filename

# Item fields copied straight onto every result row: (row column, item key, default).
_ITEM_FIELDS = (
    ("INITIAL_ENTRY_DATE", "initial_entry_date", ""),
    ("FUND_INVESTMENT", "fund_investment", ""),
    ("REALIZED_PROCEEDS", "realized_proceeds", ""),
    ("REVENUE_GROWTH", "revenue_growth", ""),
    ("EARNINGS_GROWTH", "earnings_growth", ""),
    ("GROSS_MOI", "gross_moi", ""),
    ("GROSS_IRR", "gross_irr", ""),
    ("EXIT_DATE", "exit_date", ""),
    ("HOLDING_STATUS", "holding_status", "unknown"),
    ("HOLDING_STATUS_REASON", "holding_status_reason", ""),
)


class AssetMatcher:
    def __init__(self, scope: Scope, fund_matcher: FundMatcher, filename: str,
                 client: str, model: str | None = None):
        self.scope = scope
        self.holdings = scope.holdings
        self.fund_matcher = fund_matcher
        self.filename = filename
        self.client = client
        self.model = model

    def match(self, item: dict) -> dict:
        name = item.get("holding_name_extracted", "")
        fund_hint = item.get("fund_name_extracted") or ""

        # 0. Fund pinned by the source.
        if self.scope.pinned_asset_guid:
            guid = self.scope.pinned_asset_guid
            group = self._group(guid)
            return self._try_in_group(name, item, guid, group, fund_hint) or self._no_match(item, guid, group)

        # 1. Fund named on the item: match strictly inside it.
        if fund_hint:
            guid = self.fund_matcher.match(fund_hint, self.holdings, manager=self.scope.manager)
            if guid is None:
                return self._no_match(item)
            group = self._group(guid)
            return self._try_in_group(name, item, guid, group, fund_hint) or self._no_match(item, guid, group)

        # 2. Filename names the fund (soft hint; fall through on failure).
        guid = fund_hint_from_filename(self.filename, self.scope, self.model)
        if guid is not None:
            group = self._group(guid)
            if not group.empty:
                hit = self._try_in_group(name, item, guid, group, group["ASSET"].iloc[0])
                if hit:
                    return hit

        # 3. No fund context: fuzzy across funds, then one Claude call.
        best, best_score = None, -1
        for asset_guid, group in self.holdings.groupby("ASSET_GUID"):
            m = match_holding(name, group, asset_guid=asset_guid,
                              use_claude_fallback=False, model=self.model)
            if m["match_type"] != "no_match" and m["score"] > best_score:
                best_score = m["score"]
                best = self._row(item, asset_guid, group, m, fund_hint)
        if best is None:
            unique = self.holdings[["HOLDING_GUID", "HOLDING"]].drop_duplicates()
            m = _claude_match_with_timeout(name, unique, self.model)
            if m:
                rows = self.holdings[self.holdings["HOLDING_GUID"] == m["HOLDING_GUID"]]
                if not rows.empty:
                    guid = rows.iloc[0]["ASSET_GUID"]
                    best = self._row(item, guid, self._group(guid), m, fund_hint)
        return best or self._no_match(item)

    # ── helpers ──────────────────────────────────────────────────────────────
    def _group(self, asset_guid: str) -> pd.DataFrame:
        return self.holdings[self.holdings["ASSET_GUID"] == asset_guid]

    def _try_in_group(self, name, item, asset_guid, group, fund_hint) -> dict | None:
        if group.empty:
            return None
        m = match_holding(name, group, asset_guid=asset_guid, model=self.model)
        if m["match_type"] == "no_match":
            return None
        return self._row(item, asset_guid, group, m, fund_hint)

    def _base(self, item: dict) -> dict:
        row = {
            "SOURCE_TABLE": self.client,
            "HOLDING_NAME_EXTRACTED": item.get("holding_name_extracted", ""),
            "FUND_NAME_EXTRACTED": item.get("fund_name_extracted") or "",
            "COMMENTARY": item.get("commentary", ""),
            "TABLE_DATA": str(item.get("table_data") or ""),
            "CONFIDENCE_SCORE": item.get("confidence", 0),
            "PDF_FILENAME": self.filename,
            "EXTRACTED_AT": datetime.now(timezone.utc).isoformat(),
        }
        for col, key, default in _ITEM_FIELDS:
            row[col] = item.get(key) or default
        return row

    def _row(self, item, asset_guid, group, holding_match, fund_hint) -> dict:
        dates = sorted(group["VALUATION_DATE"].dropna().astype(str).unique().tolist())
        date_match = match_valuation_date(item.get("valuation_date_extracted"), dates)
        row = self._base(item)
        row.update({
            "SOURCE_TABLE": group["SOURCE_TABLE"].iloc[0],
            "ASSET_GUID": asset_guid,
            "ASSET": group["ASSET"].iloc[0],
            "HOLDING_GUID": holding_match["HOLDING_GUID"],
            "HOLDING": holding_match["HOLDING"],
            "FUND_NAME_EXTRACTED": fund_hint,
            "VALUATION_DATE": item.get("valuation_date_extracted") or date_match["matched_date"],
            "VALUATION_DATE_MATCHED": date_match["matched_date"],
            "MATCH_SCORE": holding_match["score"],
            "MATCH_TYPE": holding_match["match_type"],
        })
        if "ENTITY_GUID" in group.columns:
            hit = group.loc[group["HOLDING_GUID"] == holding_match["HOLDING_GUID"], "ENTITY_GUID"]
            row["ENTITY_GUID"] = hit.iloc[0] if not hit.empty else None
        return self._ordered(row)

    def _no_match(self, item, asset_guid=None, group=None) -> dict:
        row = self._base(item)
        row.update({
            "ASSET_GUID": asset_guid,
            "ASSET": group["ASSET"].iloc[0] if group is not None and not group.empty else None,
            "HOLDING_GUID": None,
            "HOLDING": None,
            "VALUATION_DATE": item.get("valuation_date_extracted"),
            "VALUATION_DATE_MATCHED": None,
            "MATCH_SCORE": 0,
            "MATCH_TYPE": "no_match",
        })
        return self._ordered(row)

    @staticmethod
    def _ordered(row: dict) -> dict:
        order = ["SOURCE_TABLE", "ASSET_GUID", "ASSET", "ENTITY_GUID", "HOLDING_GUID", "HOLDING",
                 "HOLDING_NAME_EXTRACTED", "FUND_NAME_EXTRACTED", "VALUATION_DATE",
                 "VALUATION_DATE_MATCHED", "COMMENTARY", "TABLE_DATA"]
        out = {k: row[k] for k in order if k in row}
        out.update({k: v for k, v in row.items() if k not in out})
        return out
