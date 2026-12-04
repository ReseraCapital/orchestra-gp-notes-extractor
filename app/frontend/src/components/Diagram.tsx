// Flow-chart building blocks for the Documentation page. Pure HTML/CSS/SVG, no chart library.
import type { ReactNode } from "react";
import { cn } from "../lib/cn";

export const TONES = {
  default: "border-ink-200 bg-white text-ink-800",
  ink: "border-ink-900 bg-ink-900 text-white",
  blue: "border-blue-200 bg-blue-50 text-blue-900",
  purple: "border-purple-200 bg-purple-50 text-purple-900",
  emerald: "border-emerald-200 bg-emerald-50 text-emerald-900",
  amber: "border-amber-200 bg-amber-50 text-amber-900",
  red: "border-red-200 bg-red-50 text-red-900",
  teal: "border-teal-200 bg-teal-50 text-teal-900",
  muted: "border-dashed border-ink-300 bg-ink-50 text-ink-500",
} as const;
export type Tone = keyof typeof TONES;

/** One step in a flow chart. */
export function FlowBox({
  label,
  sub,
  tone = "default",
  className,
  tag,
}: {
  label: string;
  sub?: ReactNode;
  tone?: Tone;
  className?: string;
  tag?: string;
}) {
  return (
    <div className={cn("relative rounded-lg border px-3 py-2 text-center shadow-sm", TONES[tone], className)}>
      {tag && (
        <span className="absolute -top-2 left-2 rounded bg-white px-1.5 text-[9px] font-bold uppercase tracking-wider text-ink-500 ring-1 ring-ink-200">
          {tag}
        </span>
      )}
      <div className="text-[13px] font-semibold leading-snug">{label}</div>
      {sub && <div className="mt-0.5 text-[11px] leading-snug opacity-75">{sub}</div>}
    </div>
  );
}

/** Downward arrow, optionally labelled ("miss", "no fund", ...). */
export function FlowArrow({ label }: { label?: string }) {
  return (
    <div className="flex flex-col items-center py-1 text-ink-400">
      <svg width="12" height="18" viewBox="0 0 12 18" className="shrink-0" aria-hidden>
        <line x1="6" y1="0" x2="6" y2="12" stroke="currentColor" strokeWidth="1.5" />
        <path d="M1.5 11 L6 17 L10.5 11" fill="none" stroke="currentColor" strokeWidth="1.5" />
      </svg>
      {label && <span className="mt-0.5 text-[10px] font-medium text-ink-400">{label}</span>}
    </div>
  );
}

/** A vertical chart: children separated by arrows. Pass `labels[i]` to label the arrow after child i. */
export function FlowColumn({
  children,
  labels = [],
  className,
}: {
  children: ReactNode[];
  labels?: (string | undefined)[];
  className?: string;
}) {
  return (
    <div className={cn("flex flex-col items-center", className)}>
      {children.map((child, i) => (
        <div key={i} className="flex w-full flex-col items-center">
          {i > 0 && <FlowArrow label={labels[i - 1]} />}
          {child}
        </div>
      ))}
    </div>
  );
}

/** Two or more branches that run at the same time. */
export function ParallelLanes({
  title,
  lanes,
}: {
  title?: string;
  lanes: { heading: string; tone?: Tone; steps: { label: string; sub?: ReactNode }[] }[];
}) {
  return (
    <div className="w-full rounded-xl border border-dashed border-ink-300 bg-ink-50/50 p-3">
      {title && (
        <div className="mb-2 text-center text-[10px] font-semibold uppercase tracking-wider text-ink-400">{title}</div>
      )}
      <div className="grid gap-3" style={{ gridTemplateColumns: `repeat(${lanes.length}, minmax(0, 1fr))` }}>
        {lanes.map(lane => (
          <div key={lane.heading} className="flex flex-col items-stretch">
            <div className="mb-1.5 text-center text-[11px] font-semibold text-ink-500">{lane.heading}</div>
            {lane.steps.map((s, i) => (
              <div key={s.label} className="flex flex-col items-center">
                {i > 0 && <FlowArrow />}
                <FlowBox label={s.label} sub={s.sub} tone={lane.tone ?? "default"} className="w-full" />
              </div>
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}

/** A decision with outcomes side by side. */
export function Branches({
  question,
  options,
}: {
  question: string;
  options: { when: string; label: string; sub?: ReactNode; tone?: Tone }[];
}) {
  return (
    <div className="flex w-full flex-col items-center">
      <div className="rotate-0 rounded-lg border-2 border-ink-300 bg-white px-4 py-1.5 text-center text-[12px] font-semibold text-ink-700 shadow-sm">
        {question}
      </div>
      <div
        className="mt-2 grid w-full gap-3"
        style={{ gridTemplateColumns: `repeat(${options.length}, minmax(0, 1fr))` }}
      >
        {options.map(o => (
          <div key={o.when} className="flex flex-col items-center">
            <FlowArrow label={o.when} />
            <FlowBox label={o.label} sub={o.sub} tone={o.tone} className="w-full" />
          </div>
        ))}
      </div>
    </div>
  );
}

/** A write-back that a later run reads (caches). */
export function LoopBack({ label, sub }: { label: string; sub?: string }) {
  return (
    <div className="flex w-full items-center gap-2 py-1">
      <div className="flex-1 border-t border-dashed border-ink-300" />
      <div className="flex items-center gap-1.5 rounded-lg border border-dashed border-ink-300 bg-ink-50 px-3 py-1.5 text-center">
        <svg width="14" height="12" viewBox="0 0 14 12" className="shrink-0 text-ink-400" aria-hidden>
          <path d="M13 10 H4 a3 3 0 0 1 0-6 h6" fill="none" stroke="currentColor" strokeWidth="1.5" />
          <path d="M12.5 1.5 L10 4 L12.5 6.5" fill="none" stroke="currentColor" strokeWidth="1.5" />
        </svg>
        <div>
          <div className="text-[11px] font-semibold leading-snug text-ink-600">{label}</div>
          {sub && <div className="text-[10px] leading-snug text-ink-400">{sub}</div>}
        </div>
      </div>
      <div className="flex-1 border-t border-dashed border-ink-300" />
    </div>
  );
}

/** Colour legend under a diagram. */
export function Legend({ items }: { items: { tone: Tone; label: string }[] }) {
  return (
    <div className="flex flex-wrap justify-center gap-3 pt-2 text-[11px] text-ink-500">
      {items.map(i => (
        <span key={i.label} className="flex items-center gap-1.5">
          <span className={cn("h-3 w-3 rounded border", TONES[i.tone])} />
          {i.label}
        </span>
      ))}
    </div>
  );
}

export function DiagramCard({ title, children }: { title?: string; children: ReactNode }) {
  return (
    <div className="card p-5">
      {title && <div className="mb-4 text-[11px] font-semibold uppercase tracking-wider text-ink-400">{title}</div>}
      {children}
    </div>
  );
}
