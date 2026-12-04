import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { StatusBadge } from "../components/Badges";
import { JobCard } from "../components/JobCard";
import type { Job } from "../types";
import { cn } from "../lib/cn";

/** Recent jobs (live via SSE) on the left; the selected job's live view on the right. */
export default function Jobs() {
  const [params, setParams] = useSearchParams();
  const selected = params.get("job");
  const [jobs, setJobs] = useState<Job[]>([]);

  useEffect(() => {
    const es = new EventSource("/api/stream/jobs");
    es.addEventListener("jobs", e => {
      try {
        setJobs(JSON.parse((e as MessageEvent).data) as Job[]);
      } catch {}
    });
    return () => es.close();
  }, []);

  useEffect(() => {
    if (!selected && jobs.length > 0) setParams({ job: jobs[0].id }, { replace: true });
  }, [jobs, selected, setParams]);

  return (
    <div className="grid grid-cols-[22rem_1fr] gap-4">
      <div className="card overflow-hidden">
        <div className="section-title px-4 pt-3">Recent jobs</div>
        {jobs.length === 0 ? (
          <div className="empty-state text-sm">No jobs yet.</div>
        ) : (
          jobs.map(j => (
            <div
              key={j.id}
              className={cn("list-item", j.id === selected && "list-item-active")}
              onClick={() => setParams({ job: j.id })}
            >
              <div className="min-w-0 flex-1">
                <div className="truncate font-medium">{j.label}</div>
                <div className="text-xs text-ink-500">
                  {j.kind} · {new Date(j.created_at).toLocaleString()}
                </div>
              </div>
              <StatusBadge status={j.status} />
            </div>
          ))
        )}
      </div>
      <div>{selected ? <JobCard key={selected} jobId={selected} /> : null}</div>
    </div>
  );
}
