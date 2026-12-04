import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { listLogs } from "../api/client";
import { DataTable } from "../components/DataTable";

/** One row per processed document, from output/run_logs/. */
export default function Logs() {
  const { data: logs = [], isLoading } = useQuery({ queryKey: ["logs"], queryFn: listLogs });

  const rows = useMemo(
    () =>
      logs.map(l => ({
        TIMESTAMP: l.timestamp?.slice(0, 19).replace("T", " "),
        PDF_FILENAME: l.pdf_filename,
        MODE: l.mode,
        SCOPE: l.scope ? `${l.scope.how} (${l.scope.funds} fund(s))` : "",
        REPORT_DATE: l.report_date,
        RAW_COUNT: l.raw_count,
        CONSOLIDATED_COUNT: l.consolidated_count,
        MATCHES: Object.entries(l.match_summary ?? {})
          .map(([k, v]) => `${k}: ${v}`)
          .join(", "),
        SENTIMENT: Object.entries(l.sentiment_summary ?? {})
          .map(([k, v]) => `${k}: ${v}`)
          .join(", "),
        DURATION_SECONDS: l.duration_seconds,
        EXTRACTION_MODEL: l.models?.extraction,
        PARSER: l.models?.parser,
        ERRORS: (l.errors ?? []).length,
      })),
    [logs],
  );

  if (isLoading) return <div className="skeleton h-40" />;
  return (
    <DataTable
      columns={rows.length ? Object.keys(rows[0]) : []}
      rows={rows}
      emptyMessage="No runs logged yet."
    />
  );
}
