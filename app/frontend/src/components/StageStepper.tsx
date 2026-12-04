import { useEffect, useState } from "react";
import { CheckCircle2, Circle, MinusCircle, XCircle } from "lucide-react";
import type { Stage, StageStatus } from "../types";
import { cn } from "../lib/cn";

function fmtElapsed(ms: number | null | undefined): string {
  if (ms == null) return "";
  if (ms < 1000) return `${ms}ms`;
  const s = ms / 1000;
  if (s < 60) return `${s.toFixed(1)}s`;
  const m = Math.floor(s / 60);
  const r = Math.round(s - m * 60);
  return `${m}m ${r}s`;
}

function elapsedFor(stage: Stage, nowMs: number): number | null {
  if (stage.status === "done" || stage.status === "error") {
    return stage.elapsed_ms ?? null;
  }
  if (stage.status === "running" && stage.started_at) {
    try {
      const t = new Date(stage.started_at + (stage.started_at.endsWith("Z") ? "" : "Z")).getTime();
      return Math.max(0, nowMs - t);
    } catch {
      return null;
    }
  }
  return null;
}

function StageIcon({ status }: { status: StageStatus }) {
  if (status === "done") return <CheckCircle2 className="h-4 w-4 text-emerald-500" />;
  if (status === "error") return <XCircle className="h-4 w-4 text-red-500" />;
  if (status === "skipped") return <MinusCircle className="h-4 w-4 text-ink-300" />;
  if (status === "running") return <div className="h-4 w-4 animate-spin rounded-full border-2 border-blue-500 border-t-transparent" />;
  return <Circle className="h-4 w-4 text-ink-300" />;
}

function StatusText({ stage, elapsedMs }: { stage: Stage; elapsedMs: number | null }) {
  if (stage.status === "running") return <span className="text-blue-600">running · {fmtElapsed(elapsedMs)}</span>;
  if (stage.status === "done") return <span className="text-ink-500">done · {fmtElapsed(elapsedMs)}</span>;
  if (stage.status === "error") return <span className="text-red-600">error</span>;
  if (stage.status === "skipped") return <span className="text-ink-400">skipped{stage.note ? ` — ${stage.note}` : ""}</span>;
  return <span className="text-ink-400">pending</span>;
}

function MiniProgressBar({ current, total, label }: { current: number; total: number; label?: string }) {
  const pct = total > 0 ? Math.round((current / total) * 100) : 0;
  return (
    <div className="mt-1 flex items-center gap-2">
      <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-ink-200">
        <div className="h-full rounded-full bg-blue-500 transition-all" style={{ width: `${pct}%` }} />
      </div>
      <span className="min-w-[5rem] text-right text-[11px] tabular-nums text-ink-500">
        {current}/{total}{label ? ` ${label}` : ""}
      </span>
    </div>
  );
}

/**
 * Renders the chronological pipeline as a vertical stepper.
 * Stages with the same parallel_group are bracketed together
 * to indicate they run concurrently.
 */
export function StageStepper({ stages }: { stages: Stage[] }) {
  // 1Hz tick to drive live elapsed times
  const [now, setNow] = useState<number>(Date.now());
  useEffect(() => {
    const anyRunning = stages.some(s => s.status === "running");
    if (!anyRunning) return;
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [stages]);

  // Compute bracket positions: a stage is the FIRST in its group if the previous
  // stage has a different group; LAST if the next stage has a different group.
  const rows = stages.map((stage, i) => {
    const group = stage.parallel_group ?? null;
    const prevGroup = i > 0 ? (stages[i - 1].parallel_group ?? null) : null;
    const nextGroup = i < stages.length - 1 ? (stages[i + 1].parallel_group ?? null) : null;
    const isGrouped = group != null;
    const isFirstInGroup = isGrouped && group !== prevGroup;
    const isLastInGroup = isGrouped && group !== nextGroup;
    const isMiddleInGroup = isGrouped && !isFirstInGroup && !isLastInGroup;
    return { stage, isGrouped, isFirstInGroup, isLastInGroup, isMiddleInGroup };
  });

  return (
    <ol className="flex flex-col py-2">
      {rows.map(({ stage, isGrouped, isFirstInGroup, isLastInGroup, isMiddleInGroup }, i) => {
        const elapsedMs = elapsedFor(stage, now);
        const showBar = stage.status === "running" && stage.progress && stage.progress.total > 0;

        // Bracket character chosen per row position in its parallel group.
        let bracket: string | null = null;
        if (isGrouped) {
          if (isFirstInGroup && isLastInGroup) bracket = "│";
          else if (isFirstInGroup) bracket = "┌";
          else if (isLastInGroup) bracket = "└";
          else bracket = "├";
        }

        return (
          <li
            key={stage.key}
            className={cn(
              "grid grid-cols-[1.25rem_1.25rem_1fr] items-start gap-2 px-4 py-1.5",
              i > 0 && "border-t border-ink-100",
              stage.status === "running" && "bg-blue-50/40",
            )}
          >
            <div className="flex h-5 items-center justify-center font-mono text-ink-400">
              {bracket ?? ""}
            </div>
            <div className="flex h-5 items-center justify-center">
              <StageIcon status={stage.status} />
            </div>
            <div className="min-w-0">
              <div className="flex items-baseline justify-between gap-3">
                <span
                  className={cn(
                    "truncate text-sm",
                    stage.status === "skipped" ? "text-ink-400" : "text-ink-800",
                    stage.status === "running" && "font-medium",
                  )}
                >
                  {stage.label}
                </span>
                <span className="text-xs">
                  <StatusText stage={stage} elapsedMs={elapsedMs} />
                </span>
              </div>
              {showBar && stage.progress && (
                <MiniProgressBar
                  current={stage.progress.current}
                  total={stage.progress.total}
                  label={stage.progress.label}
                />
              )}
              {stage.status === "running" && stage.note && (
                <div className="mt-1 inline-block rounded bg-amber-100 px-1.5 py-0.5 text-[11px] text-amber-800">
                  {stage.note}
                </div>
              )}
            </div>
          </li>
        );
      })}
    </ol>
  );
}
