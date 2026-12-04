import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Link } from "react-router-dom";
import {
  CheckCircle2,
  ChevronDown,
  Cloud,
  CloudDownload,
  Download,
  Eye,
  FileText,
  Play,
  RefreshCw,
  Search,
  SlidersHorizontal,
  X,
} from "lucide-react";
import {
  errorMessage,
  fetchDocuments,
  getRunOptions,
  getSetupStatus,
  listPdfs,
  listSourceDocuments,
  startRun,
} from "../api/client";
import { PdfViewerModal } from "../components/PdfViewerModal";
import { SetupChecklist } from "../components/SetupChecklist";
import type { LlamaParseTier, PdfParser, RunMode } from "../types";
import { cn } from "../lib/cn";

type Tab = "cached" | "source";

export default function Pdfs() {
  const [tab, setTab] = useState<Tab>("cached");
  return (
    <div className="mx-auto max-w-6xl">
      <SetupChecklist />
      <div className="mb-5 flex items-center justify-between">
        <div className="tab-bar">
          <button className={cn("tab-btn flex items-center gap-1.5", tab === "cached" && "tab-btn-active")} onClick={() => setTab("cached")}>
            <FileText className="h-4 w-4" /> Downloaded
          </button>
          <button className={cn("tab-btn flex items-center gap-1.5", tab === "source" && "tab-btn-active")} onClick={() => setTab("source")}>
            <CloudDownload className="h-4 w-4" /> Fetch new
          </button>
        </div>
        <p className="hidden text-xs text-ink-500 md:block">
          {tab === "cached"
            ? "Select documents, then run extraction."
            : "List what your source has for a date range, then fetch."}
        </p>
      </div>
      {tab === "cached" ? <CachedPdfs onFetch={() => setTab("source")} /> : <SourceDocuments />}
    </div>
  );
}

function CachedPdfs({ onFetch }: { onFetch: () => void }) {
  const navigate = useNavigate();
  const { data: pdfs = [], isLoading, refetch } = useQuery({ queryKey: ["pdfs"], queryFn: listPdfs });
  const { data: options } = useQuery({ queryKey: ["run-options"], queryFn: getRunOptions });
  const { data: setup } = useQuery({ queryKey: ["setup-status"], queryFn: getSetupStatus });
  const [showOptions, setShowOptions] = useState(false);
  const missingKey = setup?.steps.some(st => st.key === "anthropic" && !st.done) ?? false;
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [filter, setFilter] = useState("");
  const [viewing, setViewing] = useState<string | null>(null);

  const [mode, setMode] = useState<RunMode>("both");
  const [parser, setParser] = useState<PdfParser>("llamaparse");
  const [tier, setTier] = useState<LlamaParseTier>("agentic");
  const [extractionModel, setExtractionModel] = useState("");
  const [matchingModel, setMatchingModel] = useState("");
  const [writeDb, setWriteDb] = useState(false);

  useEffect(() => {
    if (!options) return;
    const d = options.defaults;
    setMode(d.mode);
    setParser(d.parser);
    setTier(d.tier);
    setExtractionModel(d.extraction_model);
    setMatchingModel(d.matching_model);
    setWriteDb(d.write_database);
  }, [options]);

  const visible = useMemo(
    () => pdfs.filter(p => p.filename.toLowerCase().includes(filter.toLowerCase())),
    [pdfs, filter],
  );
  const toggle = (f: string) =>
    setSelected(s => {
      const n = new Set(s);
      n.has(f) ? n.delete(f) : n.add(f);
      return n;
    });
  const allVisibleSelected = visible.length > 0 && visible.every(p => selected.has(p.filename));

  const run = async () => {
    try {
      const job = await startRun({
        filenames: [...selected],
        mode,
        parser,
        tier,
        extraction_model: extractionModel || undefined,
        matching_model: matchingModel || undefined,
        write_database: writeDb,
      });
      toast.success(`Started: ${job.label}`);
      navigate(`/jobs?job=${job.id}`);
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  return (
    <div className="space-y-4">
      <div className="card">
        <button
          className="flex w-full items-center gap-3 px-4 py-3 text-left"
          onClick={() => setShowOptions(o => !o)}
        >
          <SlidersHorizontal className="h-4 w-4 text-ink-400" />
          <span className="text-sm font-medium text-ink-800">Run settings</span>
          <span className="flex flex-wrap gap-1.5">
            <span className="badge bg-ink-100 text-ink-700">{mode}</span>
            <span className="badge bg-ink-100 text-ink-700">
              {parser}
              {parser === "llamaparse" ? ` · ${tier}` : ""}
            </span>
            <span className="badge bg-ink-100 text-ink-700">{extractionModel}</span>
            {writeDb && <span className="badge bg-emerald-100 text-emerald-800">writes to DB</span>}
          </span>
          <span className="flex-1" />
          <span className="flex items-center gap-1 text-xs text-ink-500">
            {showOptions ? "Hide" : "Change"}
            <ChevronDown className={cn("h-4 w-4 transition", showOptions && "rotate-180")} />
          </span>
        </button>
        {showOptions && (
          <div className="grid grid-cols-2 gap-3 border-t border-ink-100 p-4 md:grid-cols-5">
            <Select label="Mode" value={mode} onChange={v => setMode(v as RunMode)} options={options?.modes ?? []} />
            <Select label="Parser" value={parser} onChange={v => setParser(v as PdfParser)} options={options?.parsers ?? []} />
            <Select
              label="LlamaParse tier"
              value={tier}
              onChange={v => setTier(v as LlamaParseTier)}
              options={options?.tiers ?? []}
              disabled={parser !== "llamaparse"}
            />
            <Select label="Extraction model" value={extractionModel} onChange={setExtractionModel} options={options?.models ?? []} />
            <Select label="Matching model" value={matchingModel} onChange={setMatchingModel} options={options?.models ?? []} />
            <label className="col-span-full flex items-center gap-2 text-xs text-ink-600">
              <input type="checkbox" checked={writeDb} onChange={e => setWriteDb(e.target.checked)} />
              Write results to the database for this run
            </label>
            <p className="col-span-full text-xs text-ink-400">
              These apply to this run only. Change the defaults in <Link className="underline" to="/settings#pipeline">Settings</Link>.
            </p>
          </div>
        )}
      </div>

      <div className="card overflow-hidden">
        <div className="flex items-center gap-3 border-b border-ink-200 px-4 py-2.5">
          <div className="relative max-w-sm flex-1">
            <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-400" />
            <input
              className="input pl-9"
              placeholder="Search documents"
              value={filter}
              onChange={e => setFilter(e.target.value)}
            />
          </div>
          <span className="flex-1 text-xs text-ink-500">
            {pdfs.length} document{pdfs.length === 1 ? "" : "s"}
          </span>
          <button className="btn btn-sm" onClick={() => refetch()}>
            <RefreshCw className="h-3.5 w-3.5" /> Refresh
          </button>
        </div>
        {isLoading ? (
          <div className="skeleton m-4 h-24" />
        ) : visible.length === 0 ? (
          <div className="empty-state">
            <div className="flex h-12 w-12 items-center justify-center rounded-full bg-ink-100">
              <FileText className="h-6 w-6 text-ink-400" />
            </div>
            <div className="text-sm font-medium text-ink-700">
              {pdfs.length === 0 ? "No documents yet" : "Nothing matches your search"}
            </div>
            {pdfs.length === 0 && (
              <>
                <div className="max-w-sm text-center text-xs text-ink-500">
                  Fetch GP letters from your source, or drop PDFs into the data folder.
                </div>
                <button className="btn btn-primary btn-sm mt-2" onClick={onFetch}>
                  <CloudDownload className="h-3.5 w-3.5" /> Fetch documents
                </button>
              </>
            )}
          </div>
        ) : (
          <table className="w-full text-sm">
            <thead className="bg-ink-50 text-left text-xs uppercase tracking-wide text-ink-500">
              <tr>
                <th className="w-8 px-4 py-2">
                  <input
                    type="checkbox"
                    checked={allVisibleSelected}
                    onChange={() =>
                      setSelected(allVisibleSelected ? new Set() : new Set(visible.map(p => p.filename)))
                    }
                  />
                </th>
                <th className="px-2 py-2">Document</th>
                <th className="px-2 py-2">Fund</th>
                <th className="px-2 py-2">Date</th>
                <th className="px-2 py-2">Size</th>
                <th className="px-2 py-2">Status</th>
                <th className="px-2 py-2" />
              </tr>
            </thead>
            <tbody>
              {visible.map(p => (
                <tr
                  key={p.filename}
                  onClick={() => toggle(p.filename)}
                  className={cn(
                    "cursor-pointer border-t border-ink-100 transition",
                    selected.has(p.filename) ? "bg-emerald-50/60" : "hover:bg-ink-50/60",
                  )}
                >
                  <td className="px-4 py-2.5" onClick={e => e.stopPropagation()}>
                    <input type="checkbox" checked={selected.has(p.filename)} onChange={() => toggle(p.filename)} />
                  </td>
                  <td className="px-2 py-2.5 font-medium text-ink-900">{p.filename}</td>
                  <td className="px-2 py-2 text-ink-600">{p.fund_name ?? "—"}</td>
                  <td className="px-2 py-2 text-ink-600">{p.report_date ?? "—"}</td>
                  <td className="px-2 py-2 tabular-nums text-ink-600">
                    <span className="flex items-center gap-1.5">
                      {p.size_bytes != null ? `${(p.size_bytes / 1024).toFixed(0)} KB` : "—"}
                      {p.stored !== "local" && (
                        <span title={p.stored === "cloud" ? "In cloud storage; downloaded when needed" : "On this machine and in cloud storage"}>
                          <Cloud className={cn("h-3.5 w-3.5", p.stored === "cloud" ? "text-indigo-500" : "text-ink-400")} />
                        </span>
                      )}
                    </span>
                  </td>
                  <td className="px-2 py-2">
                    {p.has_results ? (
                      <span className="badge gap-1 bg-emerald-50 text-emerald-700">
                        <CheckCircle2 className="h-3 w-3" /> Extracted
                      </span>
                    ) : (
                      <span className="badge bg-ink-100 text-ink-500">Not run</span>
                    )}
                  </td>
                  <td className="px-2 py-2 text-right" onClick={e => e.stopPropagation()}>
                    <button className="btn btn-ghost btn-sm" onClick={() => setViewing(p.filename)}>
                      <Eye className="h-3.5 w-3.5" /> View
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      {viewing && <PdfViewerModal filename={viewing} onClose={() => setViewing(null)} />}

      <div
        className={cn(
          "fixed bottom-6 left-1/2 z-20 flex -translate-x-1/2 items-center gap-3 rounded-xl bg-ink-900 py-2.5 pl-4 pr-2.5 text-white shadow-2xl transition-all",
          selected.size ? "translate-y-0 opacity-100" : "pointer-events-none translate-y-4 opacity-0",
        )}
      >
        <span className="text-sm">
          <b>{selected.size}</b> selected
        </span>
        <button className="rounded-md p-1 text-ink-400 hover:bg-white/10 hover:text-white" onClick={() => setSelected(new Set())} title="Clear selection">
          <X className="h-4 w-4" />
        </button>
        {missingKey ? (
          <Link to="/settings#api" className="btn btn-sm border-amber-300 bg-amber-400 text-ink-900 hover:bg-amber-300">
            Add your Anthropic key to run
          </Link>
        ) : (
          <button className="btn btn-sm border-transparent bg-emerald-500 text-white hover:bg-emerald-400" onClick={run}>
            <Play className="h-3.5 w-3.5" /> Run extraction
          </button>
        )}
      </div>
    </div>
  );
}

function SourceDocuments() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [since, setSince] = useState("");
  const [until, setUntil] = useState("");
  const [query, setQuery] = useState<{ since?: string; until?: string } | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());

  const { data: docs = [], isFetching, error } = useQuery({
    queryKey: ["source-docs", query],
    queryFn: () => listSourceDocuments(query?.since, query?.until),
    enabled: query !== null,
    retry: false,
  });

  const fetchSelected = async (docIds: string[] | null) => {
    try {
      const job = await fetchDocuments({ since: query?.since, until: query?.until, doc_ids: docIds });
      toast.success("Fetch started");
      queryClient.invalidateQueries({ queryKey: ["pdfs"] });
      navigate(`/jobs?job=${job.id}`);
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  return (
    <div className="space-y-4">
      <div className="card flex flex-wrap items-end gap-3 p-4">
        <label className="text-xs text-ink-600">
          Since
          <input type="date" className="input mt-1" value={since} onChange={e => setSince(e.target.value)} />
        </label>
        <label className="text-xs text-ink-600">
          Until
          <input type="date" className="input mt-1" value={until} onChange={e => setUntil(e.target.value)} />
        </label>
        <button className="btn" onClick={() => setQuery({ since: since || undefined, until: until || undefined })}>
          <Search className="h-4 w-4" /> List documents
        </button>
        <div className="flex-1" />
        <button className="btn" disabled={!query || docs.length === 0} onClick={() => fetchSelected(null)}>
          <Download className="h-4 w-4" /> Fetch all listed
        </button>
        <button className="btn btn-primary" disabled={selected.size === 0} onClick={() => fetchSelected([...selected])}>
          <Download className="h-4 w-4" /> Fetch {selected.size || ""} selected
        </button>
      </div>

      <div className="card">
        {query === null ? (
          <div className="empty-state text-sm">Pick a date range and list what the source has.</div>
        ) : isFetching ? (
          <div className="skeleton m-4 h-24" />
        ) : error ? (
          <div className="p-4 text-sm text-red-700">{errorMessage(error)}</div>
        ) : docs.length === 0 ? (
          <div className="empty-state text-sm">No documents found.</div>
        ) : (
          <table className="w-full text-sm">
            <thead className="bg-ink-50 text-left text-xs uppercase tracking-wide text-ink-500">
              <tr>
                <th className="w-8 px-4 py-2" />
                <th className="px-2 py-2">File</th>
                <th className="px-2 py-2">Title</th>
                <th className="px-2 py-2">Fund</th>
                <th className="px-2 py-2">Date</th>
                <th className="px-2 py-2">Cached</th>
              </tr>
            </thead>
            <tbody>
              {docs.map(d => (
                <tr key={d.doc_id} className="border-t border-ink-100 hover:bg-ink-50/60">
                  <td className="px-4 py-2">
                    <input
                      type="checkbox"
                      checked={selected.has(d.doc_id)}
                      onChange={() =>
                        setSelected(s => {
                          const n = new Set(s);
                          n.has(d.doc_id) ? n.delete(d.doc_id) : n.add(d.doc_id);
                          return n;
                        })
                      }
                    />
                  </td>
                  <td className="px-2 py-2 font-medium">{d.filename}</td>
                  <td className="px-2 py-2 text-ink-600">{d.title ?? "—"}</td>
                  <td className="px-2 py-2 text-ink-600">{d.fund_name ?? "—"}</td>
                  <td className="px-2 py-2 text-ink-600">{d.report_date ?? "—"}</td>
                  <td className="px-2 py-2">{d.cached && <CheckCircle2 className="h-4 w-4 text-emerald-500" />}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}

function Select({
  label,
  value,
  onChange,
  options,
  disabled,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  options: string[];
  disabled?: boolean;
}) {
  return (
    <label className="text-xs text-ink-600">
      {label}
      <select className="input mt-1" value={value} disabled={disabled} onChange={e => onChange(e.target.value)}>
        {options.map(o => (
          <option key={o} value={o}>
            {o}
          </option>
        ))}
      </select>
    </label>
  );
}
