import { useEffect, useRef } from "react";
import { toast } from "sonner";
import { X } from "lucide-react";
import { useJobStream } from "../hooks/useJobStream";
import { cancelJob } from "../api/client";
import { StatusBadge } from "./Badges";
import { StageStepper } from "./StageStepper";

interface Props {
  jobId: string;
  onClose?: () => void;
}

/** Live view of one job: stage stepper (for runs), batch progress, result and log tail. */
export function JobCard({ jobId, onClose }: Props) {
  const { job, status, log, connected } = useJobStream(jobId);
  const logRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (logRef.current) logRef.current.scrollTop = logRef.current.scrollHeight;
  }, [log.length]);

  const jobStatus = job?.status ?? "queued";
  const stages = status?.stages ?? [];
  const isRun = job?.kind === "run";

  return (
    <div className="card flex flex-col">
      <div className="flex items-center justify-between border-b border-ink-200 px-4 py-2">
        <div className="flex min-w-0 items-center gap-3">
          <span className={`h-2 w-2 shrink-0 rounded-full ${connected ? "bg-emerald-500" : "bg-ink-300"}`} />
          <h3 className="truncate font-semibold">{job?.label ?? jobId}</h3>
          <StatusBadge status={jobStatus} />
        </div>
        <div className="flex items-center gap-2">
          {jobStatus === "queued" && (
            <button
              className="btn btn-sm"
              onClick={async () => {
                const res = await cancelJob(jobId);
                res.cancelled ? toast.success("Cancelled") : toast.info("Job already started");
              }}
            >
              Cancel
            </button>
          )}
          {onClose && (
            <button className="btn btn-ghost btn-sm" onClick={onClose}>
              <X className="h-4 w-4" />
            </button>
          )}
        </div>
      </div>

      {isRun && status && (
        <div className="grid grid-cols-3 gap-3 px-4 pt-3 text-sm">
          <Field label="Current PDF" value={status.pdf_filename || "—"} />
          <Field
            label="Batch"
            value={status.total_pdfs ? `${status.current_pdf_index ?? 0} / ${status.total_pdfs}` : "—"}
          />
          <Field label="Models" value={status.models?.extraction ?? "—"} />
        </div>
      )}
      {isRun && stages.length > 0 && <StageStepper stages={stages} />}

      {job?.error && (
        <div className="mx-4 mb-3 rounded border border-red-200 bg-red-50 p-2 text-xs text-red-800">
          {job.error}
        </div>
      )}
      {job?.result && jobStatus === "done" && <JobResult kind={job.kind} result={job.result} />}

      <div className="border-t border-ink-200 bg-ink-900 px-4 py-2 text-xs text-ink-100">
        <div className="mb-1 text-ink-400">Log</div>
        <div ref={logRef} className="max-h-56 overflow-y-auto font-mono">
          {log.length === 0 ? (
            <span className="text-ink-500">waiting for output…</span>
          ) : (
            log.map((line, i) => <div key={i}>{line}</div>)
          )}
        </div>
      </div>
    </div>
  );
}

function JobResult({ kind, result }: { kind: string; result: Record<string, any> }) {
  if (kind === "run") {
    const docs: any[] = result.documents ?? [];
    return (
      <div className="mx-4 mb-3 space-y-1 text-xs">
        {docs.map(d => (
          <div key={d.filename} className="flex items-center gap-2">
            <StatusBadge status={d.status === "ok" ? "done" : d.status === "failed" ? "error" : "cancelled"} />
            <span className="truncate">{d.filename}</span>
            <span className="text-ink-500">
              {d.rows} rows{d.message ? ` — ${d.message}` : ""}
            </span>
          </div>
        ))}
      </div>
    );
  }
  if (kind === "fetch") {
    return (
      <div className="mx-4 mb-3 text-xs text-ink-600">
        Fetched {result.fetched?.length ?? 0} document(s)
        {result.failed?.length ? `, ${result.failed.length} failed` : ""}.
      </div>
    );
  }
  return (
    <div className="mx-4 mb-3 text-xs text-ink-600">
      {result.output ? `Wrote ${result.output} (${result.rows} rows)` : "Nothing to combine."}
    </div>
  );
}

function Field({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-0">
      <div className="text-xs uppercase tracking-wide text-ink-500">{label}</div>
      <div className="truncate font-medium">{value}</div>
    </div>
  );
}
