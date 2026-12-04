// Display <-> internal column names. Mirrors DISPLAY_RENAMES in
// gp_notes/output/formatting.py: saved CSVs use display names, the live
// results stream uses internal names. canonicalCol() normalizes both.

const INTERNAL_TO_DISPLAY: Record<string, string> = {
  VALUATION_DATE: "GP Letter Date",
  COMMENTARY: "GP Clipped Commentary",
  SENTIMENT: "Sentiment",
  SENTIMENT_REASON: "Sentiment Reason",
  TABLE_DATA: "Table Data",
  FUNDAMENTALS: "Fundamentals",
  FUND_OWNERSHIP_PCT: "Fund Ownership %",
  HOLDING_STATUS: "Holding Status",
  HOLDING_STATUS_REASON: "Holding Status Reason",
};

const DISPLAY_TO_INTERNAL_UPPER: Record<string, string> = Object.fromEntries(
  Object.entries(INTERNAL_TO_DISPLAY).map(([k, v]) => [v.toUpperCase(), k]),
);

/** Canonical UPPER_SNAKE (internal) key for a column, whether given its internal or display name. */
export function canonicalCol(col: string): string {
  const upper = (col ?? "").toUpperCase();
  return DISPLAY_TO_INTERNAL_UPPER[upper] ?? upper;
}

/** Read a field by internal key, falling back to its display name. */
export function pickField(row: Record<string, any> | null | undefined, internalKey: string): any {
  if (!row) return undefined;
  if (row[internalKey] !== undefined) return row[internalKey];
  const display = INTERNAL_TO_DISPLAY[internalKey];
  return display ? row[display] : undefined;
}
