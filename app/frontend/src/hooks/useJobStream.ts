import { useEffect, useState } from "react";
import type { Job, PipelineStatus } from "../types";

export interface JobStreamState {
  job: Job | null;
  status: PipelineStatus | null;
  log: string[];
  connected: boolean;
}

export function useJobStream(jobId: string | null): JobStreamState {
  const [state, setState] = useState<JobStreamState>({
    job: null,
    status: null,
    log: [],
    connected: false,
  });

  useEffect(() => {
    if (!jobId) return;
    setState({ job: null, status: null, log: [], connected: false });

    const es = new EventSource(`/api/stream/job/${jobId}`);

    es.addEventListener("open", () => {
      setState(s => ({ ...s, connected: true }));
    });

    es.addEventListener("job", e => {
      try {
        const job = JSON.parse((e as MessageEvent).data) as Job;
        setState(s => ({ ...s, job }));
      } catch {}
    });

    es.addEventListener("status", e => {
      try {
        const status = JSON.parse((e as MessageEvent).data) as PipelineStatus;
        setState(s => ({ ...s, status }));
      } catch {}
    });

    es.addEventListener("log", e => {
      try {
        const { line } = JSON.parse((e as MessageEvent).data) as { line: string };
        setState(s => ({ ...s, log: [...s.log.slice(-499), line] }));
      } catch {}
    });

    es.addEventListener("error", () => {
      setState(s => ({ ...s, connected: false }));
    });

    return () => es.close();
  }, [jobId]);

  return state;
}
