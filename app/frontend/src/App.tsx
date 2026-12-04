import type { ReactNode } from "react";
import { Link, NavLink, Route, Routes, useLocation } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Database,
  FileText,
  FolderOpen,
  History,
  Layers,
  Settings as SettingsIcon,
  type LucideIcon,
} from "lucide-react";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { Logo } from "./components/Logo";
import Pdfs from "./routes/Pdfs";
import Jobs from "./routes/Jobs";
import Results from "./routes/Results";
import Postprocess from "./routes/Postprocess";
import Mappings from "./routes/Mappings";
import Logs from "./routes/Logs";
import Documentation from "./routes/Documentation";
import Settings from "./routes/Settings";
import { getSettings, getSetupStatus } from "./api/client";
import { useUiStore } from "./store/useUiStore";
import { cn } from "./lib/cn";

interface NavItem {
  to: string;
  icon: LucideIcon;
  label: string;
  description: string;
  end?: boolean;
}

const NAV_GROUPS: { title: string; items: NavItem[] }[] = [
  {
    title: "Workflow",
    items: [
      { to: "/", icon: FileText, label: "Documents", description: "Fetch GP letters and start extraction runs", end: true },
      { to: "/jobs", icon: Activity, label: "Jobs", description: "Live progress of runs, fetches and combines" },
      { to: "/results", icon: FolderOpen, label: "Results", description: "Extracted rows per document and combined" },
      { to: "/combine", icon: Layers, label: "Combine", description: "Merge every document into one deliverable" },
    ],
  },
  {
    title: "Reference",
    items: [
      { to: "/mappings", icon: Database, label: "Holdings & mappings", description: "Your holdings and learned name matches" },
      { to: "/logs", icon: History, label: "Run logs", description: "History of every run with counts and timings" },
      { to: "/docs", icon: BookOpen, label: "Documentation", description: "How the pipeline works" },
    ],
  },
];
const SETTINGS_ITEM: NavItem = {
  to: "/settings",
  icon: SettingsIcon,
  label: "Settings",
  description: "API keys, PDF source, holdings database and defaults",
};
const ALL_ITEMS = [...NAV_GROUPS.flatMap(g => g.items), SETTINGS_ITEM];

export default function App() {
  const location = useLocation();
  const collapsed = useUiStore(s => s.sidebarCollapsed);
  const toggle = useUiStore(s => s.toggleSidebar);
  const { data: settings } = useQuery({ queryKey: ["settings"], queryFn: getSettings });
  const { data: setup } = useQuery({ queryKey: ["setup-status"], queryFn: getSetupStatus });
  const page = ALL_ITEMS.find(i => (i.end ? location.pathname === i.to : location.pathname.startsWith(i.to)));

  return (
    <div className="flex h-full">
      <aside className={cn("flex flex-col bg-ink-900 transition-all duration-200", collapsed ? "w-16" : "w-64")}>
        <div className={cn("flex items-center gap-3 px-4 py-5", collapsed && "justify-center px-2")}>
          <div className="shrink-0 drop-shadow-[0_4px_12px_rgba(99,102,241,0.35)]">
            <Logo size={36} />
          </div>
          {!collapsed && (
            <div className="min-w-0">
              <div className="truncate text-sm font-bold text-white">GP Notes Extractor</div>
              <div className="truncate text-[11px] text-ink-400">{settings?.client ?? " "}</div>
            </div>
          )}
        </div>

        <nav className={cn("flex-1 space-y-5 overflow-y-auto pt-2", collapsed ? "px-2" : "px-3")}>
          {NAV_GROUPS.map(group => (
            <div key={group.title}>
              {!collapsed && (
                <div className="mb-1.5 px-3 text-[10px] font-semibold uppercase tracking-widest text-ink-500">
                  {group.title}
                </div>
              )}
              <div className="space-y-0.5">
                {group.items.map(item => (
                  <SideLink key={item.to} item={item} collapsed={collapsed} />
                ))}
              </div>
            </div>
          ))}
        </nav>

        <div className={cn("space-y-1 border-t border-white/10 py-3", collapsed ? "px-2" : "px-3")}>
          <SideLink
            item={SETTINGS_ITEM}
            collapsed={collapsed}
            badge={setup && !setup.ready ? <span className="h-2 w-2 rounded-full bg-amber-400" /> : null}
          />
          <button
            onClick={toggle}
            title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            className={cn(
              "flex w-full items-center rounded-lg py-2 text-xs text-ink-500 transition hover:bg-white/[0.06] hover:text-ink-300",
              collapsed ? "justify-center" : "gap-2.5 px-3",
            )}
          >
            {collapsed ? <ChevronRight className="h-4 w-4" /> : <ChevronLeft className="h-4 w-4" />}
            {!collapsed && "Collapse"}
          </button>
        </div>
      </aside>

      <main className="flex flex-1 flex-col overflow-hidden bg-ink-50">
        <header className="flex h-16 shrink-0 items-center justify-between gap-4 border-b border-ink-200/80 bg-white px-8">
          <div className="min-w-0">
            <h1 className="truncate text-base font-semibold text-ink-900">{page?.label ?? ""}</h1>
            <p className="truncate text-xs text-ink-500">{page?.description ?? ""}</p>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            {settings && (
              <>
                <Chip label="Source" value={settings.source === "factset" ? "FactSet" : "Local folder"} />
                <Chip label="Holdings" value={settings.holdings === "sql" ? "Database" : "File"} />
                <Chip label="Storage" value={{ local: "This machine", azure: "Azure Blob", s3: "Amazon S3" }[settings.storage] ?? settings.storage} />
                {settings.database_output.enabled && <Chip label="DB output" value="On" />}
              </>
            )}
            {setup &&
              (setup.ready ? (
                <span className="badge gap-1 bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200">
                  <CheckCircle2 className="h-3 w-3" /> Ready
                </span>
              ) : (
                <Link to="/settings" className="badge gap-1 bg-amber-50 text-amber-800 ring-1 ring-amber-200 hover:bg-amber-100">
                  <AlertTriangle className="h-3 w-3" /> Setup incomplete
                </Link>
              ))}
          </div>
        </header>
        <div id="main-scroll" className="flex-1 overflow-auto px-8 py-6">
          <ErrorBoundary>
            <Routes>
              <Route path="/" element={<Pdfs />} />
              <Route path="/jobs" element={<Jobs />} />
              <Route path="/results" element={<Results />} />
              <Route path="/combine" element={<Postprocess />} />
              <Route path="/postprocess" element={<Postprocess />} />
              <Route path="/mappings" element={<Mappings />} />
              <Route path="/logs" element={<Logs />} />
              <Route path="/docs" element={<Documentation />} />
              <Route path="/settings" element={<Settings />} />
            </Routes>
          </ErrorBoundary>
        </div>
      </main>
    </div>
  );
}

function SideLink({ item, collapsed, badge }: { item: NavItem; collapsed: boolean; badge?: ReactNode }) {
  const Icon = item.icon;
  return (
    <NavLink
      to={item.to}
      end={item.end}
      title={collapsed ? item.label : undefined}
      className={({ isActive }) =>
        cn(
          "relative flex items-center rounded-lg text-[13px] font-medium transition",
          collapsed ? "justify-center p-2.5" : "gap-2.5 px-3 py-2",
          isActive ? "bg-white/10 text-white" : "text-ink-400 hover:bg-white/[0.06] hover:text-ink-200",
        )
      }
    >
      {({ isActive }) => (
        <>
          {isActive && !collapsed && <span className="absolute left-0 top-1.5 h-[calc(100%-12px)] w-0.5 rounded-full bg-indigo-400" />}
          <Icon className="h-[18px] w-[18px] shrink-0" />
          {!collapsed && <span className="flex-1 truncate">{item.label}</span>}
          {badge && (collapsed ? <span className="absolute right-1.5 top-1.5">{badge}</span> : badge)}
        </>
      )}
    </NavLink>
  );
}

function Chip({ label, value }: { label: string; value: string }) {
  return (
    <span className="hidden items-center gap-1 rounded-full bg-ink-100 px-2.5 py-1 text-[11px] text-ink-500 md:inline-flex">
      {label}
      <span className="font-semibold text-ink-800">{value}</span>
    </span>
  );
}
