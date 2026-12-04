import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Download } from "lucide-react";
import { downloadUrl, listResults, readCombined, readResultFile } from "../api/client";
import { DataTable } from "../components/DataTable";
import { CellAuto } from "../components/CellRenderers";
import type { ResultGroup, TableJson } from "../types";
import { cn } from "../lib/cn";

type View = "consolidated" | "raw";

/** Per-PDF results (latest run of each PDF) and the combined deliverable. */
export default function Results() {
  const { data: groups = [], isLoading } = useQuery({ queryKey: ["results"], queryFn: listResults });
  const [selected, setSelected] = useState<string | "__combined__">("__combined__");

  return (
    <div className="grid grid-cols-[18rem_1fr] gap-4">
      <div className="card overflow-hidden">
        <div
          className={cn("list-item font-semibold", selected === "__combined__" && "list-item-active")}
          onClick={() => setSelected("__combined__")}
        >
          Combined results
        </div>
        <div className="section-title px-4 pt-3">Per PDF</div>
        {isLoading ? (
          <div className="skeleton m-4 h-16" />
        ) : groups.length === 0 ? (
          <div className="empty-state text-sm">No results yet.</div>
        ) : (
          groups.map(g => (
            <div
              key={g.safe_name}
              className={cn("list-item", selected === g.safe_name && "list-item-active")}
              onClick={() => setSelected(g.safe_name)}
            >
              <div className="min-w-0 flex-1">
                <div className="truncate">{g.pdf}</div>
                <div className="text-xs text-ink-500">
                  {formatTs(g.latest_ts)}
                  {g.rows != null ? ` · ${g.rows} rows` : ""}
                  {g.run_count > 1 ? ` · ${g.run_count} runs` : ""}
                </div>
              </div>
            </div>
          ))
        )}
      </div>
      <div className="min-w-0">
        {selected === "__combined__" ? (
          <CombinedView />
        ) : (
          <PdfView group={groups.find(g => g.safe_name === selected)} />
        )}
      </div>
    </div>
  );
}

function CombinedView() {
  const { data, isLoading } = useQuery({ queryKey: ["combined"], queryFn: readCombined });
  if (isLoading) return <div className="skeleton h-40" />;
  if (!data?.path)
    return <div className="card empty-state text-sm">No combined file yet. Use Combine in the sidebar to build it.</div>;
  return (
    <ResultTable
      table={data}
      toolbar={
        <>
          <a className="btn btn-sm" href={downloadUrl("combined_results.csv")}>
            <Download className="h-3.5 w-3.5" /> CSV
          </a>
          <a className="btn btn-sm" href={downloadUrl("combined_results.xlsx")}>
            <Download className="h-3.5 w-3.5" /> XLSX
          </a>
        </>
      }
    />
  );
}

function PdfView({ group }: { group: ResultGroup | undefined }) {
  const [view, setView] = useState<View>("consolidated");
  const file = group ? (view === "raw" ? group.files.raw : group.files.consolidated) : undefined;
  const { data, isLoading } = useQuery({
    queryKey: ["result-file", file],
    queryFn: () => readResultFile(file!),
    enabled: !!file,
  });
  if (!group) return null;
  return (
    <div className="space-y-3">
      <div className="flex items-center gap-3">
        <div className="tab-bar">
          {(["consolidated", "raw"] as View[]).map(v => (
            <button key={v} className={cn("tab-btn", view === v && "tab-btn-active")} onClick={() => setView(v)}>
              {v === "consolidated" ? "Consolidated" : "Raw matches"}
            </button>
          ))}
        </div>
        <span className="text-xs text-ink-500">{file ?? "file not available"}</span>
      </div>
      {!file ? (
        <div className="card empty-state text-sm">This run did not produce a {view} file.</div>
      ) : isLoading || !data ? (
        <div className="skeleton h-40" />
      ) : (
        <ResultTable
          table={data}
          toolbar={
            <a className="btn btn-sm" href={downloadUrl(`runs/${file}`)}>
              <Download className="h-3.5 w-3.5" /> Download
            </a>
          }
        />
      )}
    </div>
  );
}

function ResultTable({ table, toolbar }: { table: TableJson; toolbar?: React.ReactNode }) {
  return (
    <DataTable
      columns={table.columns}
      rows={table.rows}
      toolbar={toolbar}
      renderCell={(col, value) => <CellAuto col={col} value={value} />}
    />
  );
}

function formatTs(ts: string): string {
  // 20261101_120000 -> 2026-11-01 12:00 UTC
  const m = ts.match(/^(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})/);
  return m ? `${m[1]}-${m[2]}-${m[3]} ${m[4]}:${m[5]} UTC` : ts;
}
