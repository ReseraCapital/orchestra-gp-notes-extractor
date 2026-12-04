// Small form primitives used by the Settings page.
import { useState, type ReactNode } from "react";
import { CheckCircle2, Eye, EyeOff, Loader2, Plus, Trash2, Wifi, XCircle } from "lucide-react";
import { testConnection, errorMessage } from "../api/client";
import type { ConnectionTest, SecretStatus, TestTarget } from "../types";
import { cn } from "../lib/cn";

export function Field({
  label,
  help,
  children,
  className,
}: {
  label: string;
  help?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <label className={cn("block", className)}>
      <span className="mb-1 block text-[13px] font-medium text-ink-800">{label}</span>
      {children}
      {help && <span className="mt-1 block text-xs leading-relaxed text-ink-500">{help}</span>}
    </label>
  );
}

export function TextInput({
  value,
  onChange,
  placeholder,
  mono,
  type = "text",
}: {
  value: string | number | null | undefined;
  onChange: (v: string) => void;
  placeholder?: string;
  mono?: boolean;
  type?: string;
}) {
  return (
    <input
      type={type}
      className={cn("input", mono && "font-mono text-[13px]")}
      value={value ?? ""}
      placeholder={placeholder}
      onChange={e => onChange(e.target.value)}
      spellCheck={false}
    />
  );
}

export function TextArea({
  value,
  onChange,
  rows = 8,
  placeholder,
}: {
  value: string | null | undefined;
  onChange: (v: string) => void;
  rows?: number;
  placeholder?: string;
}) {
  return (
    <textarea
      className="input resize-y font-mono text-[12.5px] leading-relaxed"
      rows={rows}
      value={value ?? ""}
      placeholder={placeholder}
      spellCheck={false}
      onChange={e => onChange(e.target.value)}
    />
  );
}

export function SelectInput({
  value,
  onChange,
  options,
}: {
  value: string | null | undefined;
  onChange: (v: string) => void;
  options: (string | { value: string; label: string })[];
}) {
  return (
    <select className="input" value={value ?? ""} onChange={e => onChange(e.target.value)}>
      {options.map(o => {
        const opt = typeof o === "string" ? { value: o, label: o } : o;
        return (
          <option key={opt.value} value={opt.value}>
            {opt.label}
          </option>
        );
      })}
    </select>
  );
}

/** Pill-style single choice, for 2-4 options with descriptions. */
export function Segmented<T extends string>({
  value,
  onChange,
  options,
}: {
  value: T;
  onChange: (v: T) => void;
  options: { value: T; label: string; hint?: string }[];
}) {
  return (
    <div className="grid gap-2" style={{ gridTemplateColumns: `repeat(${options.length}, minmax(0, 1fr))` }}>
      {options.map(o => (
        <button
          type="button"
          key={o.value}
          onClick={() => onChange(o.value)}
          className={cn(
            "rounded-lg border px-3 py-2.5 text-left transition",
            value === o.value
              ? "border-ink-900 bg-ink-900 text-white shadow-sm"
              : "border-ink-200 bg-white text-ink-700 hover:border-ink-300 hover:bg-ink-50",
          )}
        >
          <div className="text-sm font-semibold">{o.label}</div>
          {o.hint && (
            <div className={cn("mt-0.5 text-xs", value === o.value ? "text-ink-300" : "text-ink-500")}>{o.hint}</div>
          )}
        </button>
      ))}
    </div>
  );
}

export function Toggle({
  checked,
  onChange,
  label,
  help,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  label: string;
  help?: string;
}) {
  return (
    <button
      type="button"
      onClick={() => onChange(!checked)}
      className="flex w-full items-start gap-3 rounded-lg border border-ink-200 bg-white p-3 text-left transition hover:bg-ink-50"
    >
      <span
        className={cn(
          "relative mt-0.5 inline-flex h-5 w-9 shrink-0 rounded-full transition",
          checked ? "bg-emerald-500" : "bg-ink-300",
        )}
      >
        <span
          className={cn(
            "absolute top-0.5 h-4 w-4 rounded-full bg-white shadow transition-all",
            checked ? "left-[18px]" : "left-0.5",
          )}
        />
      </span>
      <span>
        <span className="block text-sm font-medium text-ink-800">{label}</span>
        {help && <span className="block text-xs text-ink-500">{help}</span>}
      </span>
    </button>
  );
}

/**
 * A secret (API key, database URL). The saved value is never shown: only
 * whether it is set and a masked preview. Typing a new value stages it for
 * saving; "Remove" stages clearing it.
 */
export function SecretInput({
  secret,
  draft,
  onDraft,
  placeholder,
}: {
  secret: SecretStatus | undefined;
  draft: string | null | undefined; // undefined = unchanged, null = clear, string = new value
  onDraft: (v: string | null | undefined) => void;
  placeholder?: string;
}) {
  const [show, setShow] = useState(false);
  if (!secret) return null;
  const clearing = draft === null;
  const editing = typeof draft === "string";
  return (
    <div className="block">
      <div className="mb-1 flex items-center justify-between">
        <span className="text-[13px] font-medium text-ink-800">{secret.label}</span>
        <span
          className={cn(
            "badge",
            clearing
              ? "bg-red-100 text-red-700"
              : editing
                ? "bg-amber-100 text-amber-800"
                : secret.is_set
                  ? "bg-emerald-100 text-emerald-800"
                  : "bg-ink-100 text-ink-500",
          )}
        >
          {clearing ? "will be removed" : editing ? "unsaved" : secret.is_set ? `set · ${secret.preview}` : "not set"}
        </span>
      </div>
      <div className="flex gap-2">
        <div className="relative flex-1">
          <input
            type={show ? "text" : "password"}
            className="input pr-9 font-mono text-[13px]"
            autoComplete="off"
            spellCheck={false}
            value={editing ? draft : ""}
            placeholder={secret.is_set ? "•••••••••• (saved; type to replace)" : placeholder ?? "Paste value"}
            onChange={e => onDraft(e.target.value === "" ? undefined : e.target.value)}
          />
          <button
            type="button"
            className="absolute right-2 top-1/2 -translate-y-1/2 text-ink-400 hover:text-ink-700"
            onClick={() => setShow(s => !s)}
            title={show ? "Hide" : "Show what you're typing"}
          >
            {show ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
          </button>
        </div>
        {secret.is_set && !editing && (
          <button
            type="button"
            className={cn("btn btn-sm", clearing && "border-red-300 text-red-700")}
            onClick={() => onDraft(clearing ? undefined : null)}
          >
            {clearing ? "Undo" : "Remove"}
          </button>
        )}
      </div>
      <span className="mt-1 block text-xs text-ink-500">
        {secret.help} <span className="font-mono text-ink-400">({secret.key})</span>
      </span>
    </div>
  );
}

/** Editable list of key → value pairs (query params, column mappings, aliases). */
export function KeyValueEditor({
  value,
  onChange,
  keyPlaceholder = "key",
  valuePlaceholder = "value",
}: {
  value: Record<string, any> | null | undefined;
  onChange: (v: Record<string, string>) => void;
  keyPlaceholder?: string;
  valuePlaceholder?: string;
}) {
  const entries = Object.entries(value ?? {}).map(([k, v]) => [k, v == null ? "" : String(v)] as [string, string]);
  const update = (next: [string, string][]) => onChange(Object.fromEntries(next));
  return (
    <div className="space-y-2">
      {entries.map(([k, v], i) => (
        <div key={i} className="flex gap-2">
          <input
            className="input font-mono text-[13px]"
            value={k}
            placeholder={keyPlaceholder}
            onChange={e => update(entries.map((p, j) => (j === i ? [e.target.value, p[1]] : p)))}
          />
          <input
            className="input font-mono text-[13px]"
            value={v}
            placeholder={valuePlaceholder}
            onChange={e => update(entries.map((p, j) => (j === i ? [p[0], e.target.value] : p)))}
          />
          <button
            type="button"
            className="btn btn-ghost btn-sm text-ink-400 hover:text-red-600"
            onClick={() => update(entries.filter((_, j) => j !== i))}
            title="Remove"
          >
            <Trash2 className="h-4 w-4" />
          </button>
        </div>
      ))}
      <button
        type="button"
        className="btn btn-sm"
        onClick={() => update([...entries, [entries.some(([k]) => k === "") ? `key${entries.length + 1}` : "", ""]])}
      >
        <Plus className="h-3.5 w-3.5" /> Add
      </button>
    </div>
  );
}

/**
 * "Test connection" button with inline result. `beforeTest` lets the page save
 * pending edits first, so the test runs against what the user sees.
 */
export function TestButton({
  target,
  beforeTest,
  label = "Test connection",
}: {
  target: TestTarget;
  beforeTest?: () => Promise<boolean>;
  label?: string;
}) {
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<ConnectionTest | null>(null);
  const run = async () => {
    setBusy(true);
    setResult(null);
    try {
      if (beforeTest && !(await beforeTest())) return;
      setResult(await testConnection(target));
    } catch (e) {
      setResult({ ok: false, message: errorMessage(e), seconds: 0 });
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="space-y-2">
      <button type="button" className="btn" onClick={run} disabled={busy}>
        {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Wifi className="h-4 w-4" />}
        {busy ? "Testing…" : label}
      </button>
      {result && (
        <div
          className={cn(
            "flex items-start gap-2 rounded-lg border px-3 py-2 text-sm",
            result.ok ? "border-emerald-200 bg-emerald-50 text-emerald-900" : "border-red-200 bg-red-50 text-red-900",
          )}
        >
          {result.ok ? (
            <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
          ) : (
            <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-600" />
          )}
          <span className="break-words">
            {result.message}
            {result.seconds > 0 && <span className="ml-1 text-xs opacity-60">({result.seconds}s)</span>}
          </span>
        </div>
      )}
    </div>
  );
}

export function Section({
  id,
  title,
  description,
  children,
  aside,
}: {
  id: string;
  title: string;
  description?: ReactNode;
  children: ReactNode;
  aside?: ReactNode;
}) {
  return (
    <section id={id} className="card scroll-mt-6 p-6">
      <div className="mb-5 flex items-start justify-between gap-4">
        <div>
          <h2 className="text-base font-semibold text-ink-900">{title}</h2>
          {description && <p className="mt-1 max-w-2xl text-sm text-ink-500">{description}</p>}
        </div>
        {aside}
      </div>
      <div className="space-y-5">{children}</div>
    </section>
  );
}

export function Collapsible({ title, children, defaultOpen = false }: { title: string; children: ReactNode; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className="rounded-lg border border-ink-200">
      <button
        type="button"
        onClick={() => setOpen(o => !o)}
        className="flex w-full items-center justify-between px-4 py-2.5 text-left text-sm font-medium text-ink-700 hover:bg-ink-50"
      >
        {title}
        <span className="text-xs text-ink-400">{open ? "Hide" : "Show"}</span>
      </button>
      {open && <div className="space-y-4 border-t border-ink-200 p-4">{children}</div>}
    </div>
  );
}
