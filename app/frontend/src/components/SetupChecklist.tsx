// First-run checklist: shown until every required setting is in place.
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight, CheckCircle2, Circle, Sparkles } from "lucide-react";
import { getSetupStatus } from "../api/client";
import { cn } from "../lib/cn";

const ANCHOR: Record<string, string> = {
  settings: "general",
  anthropic: "api",
  llamaparse: "api",
  factset: "source",
  source: "source",
  holdings: "holdings",
};

export function SetupChecklist() {
  const { data } = useQuery({ queryKey: ["setup-status"], queryFn: getSetupStatus });
  if (!data || data.ready) return null;
  const done = data.steps.filter(s => s.done).length;

  return (
    <div className="card mb-6 overflow-hidden">
      <div className="flex items-center justify-between gap-4 bg-gradient-to-r from-ink-900 to-ink-700 px-5 py-4 text-white">
        <div className="flex items-center gap-3">
          <Sparkles className="h-5 w-5 text-amber-300" />
          <div>
            <div className="font-semibold">Finish setting up</div>
            <div className="text-xs text-ink-300">
              {done} of {data.steps.length} done. Runs need these before they can extract anything.
            </div>
          </div>
        </div>
        <Link to="/settings" className="btn btn-sm border-white/20 bg-white/10 text-white hover:bg-white/20">
          Open settings <ArrowRight className="h-3.5 w-3.5" />
        </Link>
      </div>
      <div className="h-1 bg-ink-100">
        <div className="h-1 bg-emerald-500 transition-all" style={{ width: `${(done / data.steps.length) * 100}%` }} />
      </div>
      <ul className="grid gap-1 p-3 sm:grid-cols-2 lg:grid-cols-3">
        {data.steps.map(step => (
          <li key={step.key}>
            <Link
              to={`/settings#${ANCHOR[step.key] ?? "api"}`}
              className={cn(
                "flex items-center gap-2 rounded-lg px-3 py-2 text-sm transition hover:bg-ink-50",
                step.done ? "text-ink-400 line-through" : "text-ink-800",
              )}
            >
              {step.done ? (
                <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-500" />
              ) : (
                <Circle className="h-4 w-4 shrink-0 text-ink-300" />
              )}
              {step.label}
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}
