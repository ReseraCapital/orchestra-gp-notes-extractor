import { cn } from "../lib/cn";

export function SentimentBadge({ score }: { score: number | string | null | undefined }) {
  if (score === null || score === undefined || score === "") return null;
  const s = Number(score);
  if (Number.isNaN(s)) return null;
  const color = {
    1: "bg-red-600 text-white",
    2: "bg-orange-500 text-white",
    3: "bg-yellow-400 text-ink-900",
    4: "bg-emerald-500 text-white",
    5: "bg-emerald-700 text-white",
  }[Math.round(s) as 1 | 2 | 3 | 4 | 5];
  return <span className={cn("badge", color || "bg-ink-200")}>{s}</span>;
}

export function MatchTypeBadge({ type }: { type: string | null | undefined }) {
  if (!type) return null;
  const map: Record<string, string> = {
    exact: "bg-emerald-100 text-emerald-800",
    fuzzy: "bg-yellow-100 text-yellow-800",
    claude: "bg-purple-100 text-purple-800",
    cached: "bg-cyan-100 text-cyan-800",
    no_match: "bg-red-100 text-red-800",
  };
  return <span className={cn("badge", map[type] || "bg-ink-100 text-ink-700")}>{type}</span>;
}

export function StatusBadge({ status }: { status: string }) {
  const map: Record<string, string> = {
    queued: "bg-ink-200 text-ink-700",
    running: "bg-blue-100 text-blue-800",
    done: "bg-emerald-100 text-emerald-800",
    error: "bg-red-100 text-red-800",
    cancelled: "bg-ink-200 text-ink-600",
    idle: "bg-ink-100 text-ink-600",
  };
  return <span className={cn("badge", map[status] || "bg-ink-100 text-ink-700")}>{status}</span>;
}
