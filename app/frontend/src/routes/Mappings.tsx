import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { RefreshCw } from "lucide-react";
import { errorMessage, getFundMapping, getHoldings, getNameMapping, reloadHoldings } from "../api/client";
import { DataTable } from "../components/DataTable";
import { cn } from "../lib/cn";

type Tab = "names" | "funds" | "holdings";

/** Persistent match caches (names / funds) and the reference holdings from the database. */
export default function Mappings() {
  const [tab, setTab] = useState<Tab>("names");
  return (
    <div className="space-y-4">
      <div className="tab-bar w-fit">
        {(
          [
            ["names", "Company name matches"],
            ["funds", "Fund name matches"],
            ["holdings", "Reference holdings"],
          ] as [Tab, string][]
        ).map(([t, label]) => (
          <button key={t} className={cn("tab-btn", tab === t && "tab-btn-active")} onClick={() => setTab(t)}>
            {label}
          </button>
        ))}
      </div>
      {tab === "holdings" ? <Holdings /> : <MappingTable kind={tab} />}
    </div>
  );
}

function MappingTable({ kind }: { kind: "names" | "funds" }) {
  const { data, isLoading } = useQuery({
    queryKey: ["mapping", kind],
    queryFn: kind === "names" ? getNameMapping : getFundMapping,
  });
  if (isLoading || !data) return <div className="skeleton h-40" />;
  // Flatten {key, value:{...}} into one row per entry.
  const rows = data.entries.map(e => ({
    extracted: kind === "names" ? e.key.split("||")[0] : e.key,
    ...(kind === "names" ? { asset_guid: e.key.split("||")[1] ?? "" } : {}),
    ...(typeof e.value === "object" && e.value !== null ? e.value : { value: e.value }),
  }));
  const columns = Array.from(new Set(rows.flatMap(r => Object.keys(r))));
  return (
    <DataTable
      columns={columns}
      rows={rows}
      emptyMessage="No cached matches yet — they appear after the first run."
    />
  );
}

function Holdings() {
  const queryClient = useQueryClient();
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  const { data, isLoading, error } = useQuery({
    queryKey: ["holdings", search],
    queryFn: () => getHoldings(search),
    retry: false,
  });

  const reload = async () => {
    try {
      const res = await reloadHoldings();
      toast.success(`Reloaded ${res.rows} holdings rows`);
      queryClient.invalidateQueries({ queryKey: ["holdings"] });
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  return (
    <div className="space-y-3">
      <form
        className="flex items-center gap-2"
        onSubmit={e => {
          e.preventDefault();
          setSearch(q);
        }}
      >
        <input className="input max-w-sm" placeholder="Search fund or company" value={q} onChange={e => setQ(e.target.value)} />
        <button className="btn" type="submit">
          Search
        </button>
        <button className="btn" type="button" onClick={reload}>
          <RefreshCw className="h-4 w-4" /> Reload from database
        </button>
        {data && (
          <span className="text-xs text-ink-500">
            showing {data.rows.length} of {data.row_count} matching ({data.total} total)
          </span>
        )}
      </form>
      {error ? (
        <div className="card p-4 text-sm text-red-700">{errorMessage(error)}</div>
      ) : isLoading || !data ? (
        <div className="skeleton h-40" />
      ) : (
        <DataTable columns={data.columns} rows={data.rows} />
      )}
    </div>
  );
}
