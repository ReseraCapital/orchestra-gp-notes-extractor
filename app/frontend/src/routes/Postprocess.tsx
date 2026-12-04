import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { toast } from "sonner";
import { Layers } from "lucide-react";
import { combineResults, errorMessage, getSettings } from "../api/client";

/** Combine every PDF's latest consolidated results into combined_results.csv/.xlsx. */
export default function Postprocess() {
  const navigate = useNavigate();
  const { data: settings } = useQuery({ queryKey: ["settings"], queryFn: getSettings });
  const [writeDb, setWriteDb] = useState(false);
  const dbEnabled = settings?.database_output.enabled ?? false;

  const run = async () => {
    try {
      const job = await combineResults(writeDb && dbEnabled);
      toast.success("Combine started");
      navigate(`/jobs?job=${job.id}`);
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  return (
    <div className="max-w-2xl space-y-4">
      <div className="card p-5">
        <div className="mb-1 flex items-center gap-2 font-semibold">
          <Layers className="h-4 w-4" /> Combine results
        </div>
        <p className="mb-4 text-sm text-ink-600">
          Merges the latest run of every PDF into one deliverable,{" "}
          <code className="text-xs">output/combined_results.csv</code> (+ .xlsx). When the same holding and quarter
          appear in several PDFs they collapse into one row: commentaries are concatenated, the strongest
          sentiment wins, and the source filenames are listed. Each row is stamped with a{" "}
          <code className="text-xs">VALIDATION_STATUS</code>.
        </p>
        <label className={`mb-4 flex items-center gap-2 text-sm ${dbEnabled ? "" : "text-ink-400"}`}>
          <input
            type="checkbox"
            disabled={!dbEnabled}
            checked={writeDb && dbEnabled}
            onChange={e => setWriteDb(e.target.checked)}
          />
          Also write to the results database
          {dbEnabled
            ? ` (${settings?.database_output.schema ? settings.database_output.schema + "." : ""}${settings?.database_output.table})`
            : " — turn on database output in Settings → Output"}
        </label>
        <button className="btn btn-primary" onClick={run}>
          Combine
        </button>
      </div>
    </div>
  );
}
