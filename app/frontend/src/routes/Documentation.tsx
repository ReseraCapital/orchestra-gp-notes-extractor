// In-app documentation with flow charts. The same material, in markdown, lives in
// docs/architecture.md (Mermaid diagrams) and the other docs/*.md guides.
import { useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import {
  Activity,
  AlertTriangle,
  BookOpen,
  Columns3,
  FolderTree,
  GitCompareArrows,
  Layers,
  LayoutDashboard,
  ListChecks,
  Rocket,
  ScanSearch,
  Settings2,
  Sigma,
  Workflow,
  type LucideIcon,
} from "lucide-react";
import {
  Branches,
  DiagramCard,
  FlowArrow,
  FlowBox,
  FlowColumn,
  Legend,
  LoopBack,
  ParallelLanes,
} from "../components/Diagram";
import { cn } from "../lib/cn";

const SECTIONS: { id: string; label: string; icon: LucideIcon }[] = [
  { id: "overview", label: "Overview", icon: BookOpen },
  { id: "architecture", label: "Architecture", icon: Workflow },
  { id: "setup", label: "Getting started", icon: Rocket },
  { id: "workflow", label: "Typical workflow", icon: ListChecks },
  { id: "pipeline", label: "Extraction pipeline", icon: Activity },
  { id: "scope", label: "Fund scoping", icon: ScanSearch },
  { id: "matching", label: "Matching logic", icon: GitCompareArrows },
  { id: "consolidate", label: "Consolidate & score", icon: Sigma },
  { id: "combine", label: "Combine", icon: Layers },
  { id: "pages", label: "Page-by-page guide", icon: LayoutDashboard },
  { id: "outputs", label: "Outputs & columns", icon: Columns3 },
  { id: "files", label: "Files & folders", icon: FolderTree },
  { id: "config", label: "Configuration", icon: Settings2 },
  { id: "faq", label: "Troubleshooting", icon: AlertTriangle },
];

// ── prose helpers ────────────────────────────────────────────────────────────
function Section({ id, title, icon: Icon, children }: { id: string; title: string; icon: LucideIcon; children: ReactNode }) {
  return (
    <section id={id} className="scroll-mt-4">
      <div className="mb-3 flex items-center gap-2.5">
        <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-ink-900 text-white">
          <Icon className="h-4 w-4" />
        </div>
        <h2 className="text-lg font-bold tracking-tight text-ink-900">{title}</h2>
      </div>
      <div className="space-y-4">{children}</div>
    </section>
  );
}
const P = ({ children }: { children: ReactNode }) => (
  <p className="text-[13.5px] leading-relaxed text-ink-700">{children}</p>
);
const Code = ({ children }: { children: ReactNode }) => (
  <code className="rounded bg-ink-100 px-1 py-0.5 font-mono text-[12px] text-ink-800">{children}</code>
);
function Callout({ tone = "blue", title, children }: { tone?: "blue" | "amber" | "emerald"; title: string; children: ReactNode }) {
  const styles = { blue: "border-blue-200 bg-blue-50/60", amber: "border-amber-200 bg-amber-50/60", emerald: "border-emerald-200 bg-emerald-50/60" }[tone];
  return (
    <div className={cn("rounded-lg border px-4 py-3", styles)}>
      <div className="mb-1 text-[12px] font-bold uppercase tracking-wide text-ink-700">{title}</div>
      <div className="text-[13px] leading-relaxed text-ink-700">{children}</div>
    </div>
  );
}
function DocTable({ head, rows }: { head: string[]; rows: ReactNode[][] }) {
  return (
    <div className="card overflow-x-auto">
      <table className="w-full text-left text-[12.5px]">
        <thead>
          <tr className="border-b border-ink-200 bg-ink-50/80">
            {head.map(h => (
              <th key={h} className="px-3 py-2 text-[11px] font-semibold uppercase tracking-wider text-ink-500">{h}</th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-ink-100">
          {rows.map((r, i) => (
            <tr key={i} className="align-top">
              {r.map((c, j) => (
                <td key={j} className="px-3 py-2 leading-relaxed text-ink-700">{c}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
function Steps({ items }: { items: { title: string; body: ReactNode }[] }) {
  return (
    <ol className="space-y-3">
      {items.map((it, i) => (
        <li key={i} className="flex gap-3">
          <div className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-ink-900 text-[11px] font-bold text-white">
            {i + 1}
          </div>
          <div>
            <div className="text-[13.5px] font-semibold text-ink-800">{it.title}</div>
            <div className="text-[13px] leading-relaxed text-ink-600">{it.body}</div>
          </div>
        </li>
      ))}
    </ol>
  );
}

// ── page ─────────────────────────────────────────────────────────────────────
export default function Documentation() {
  const [active, setActive] = useState(SECTIONS[0].id);

  useEffect(() => {
    const observer = new IntersectionObserver(
      entries => {
        const visible = entries.filter(e => e.isIntersecting).sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top);
        if (visible[0]) setActive(visible[0].target.id);
      },
      { root: document.getElementById("main-scroll"), rootMargin: "0px 0px -70% 0px" },
    );
    SECTIONS.forEach(s => {
      const el = document.getElementById(s.id);
      if (el) observer.observe(el);
    });
    return () => observer.disconnect();
  }, []);

  const scrollTo = (id: string) => {
    document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });
    setActive(id);
  };

  return (
    <div className="mx-auto flex max-w-6xl gap-8">
      <nav className="sticky top-0 hidden h-fit w-52 shrink-0 self-start lg:block">
        <div className="mb-2 px-2.5 text-[10px] font-semibold uppercase tracking-widest text-ink-400">On this page</div>
        <div className="space-y-0.5">
          {SECTIONS.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              onClick={() => scrollTo(id)}
              className={cn(
                "flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-[12.5px] font-medium transition",
                active === id ? "bg-ink-900 text-white" : "text-ink-500 hover:bg-ink-100 hover:text-ink-700",
              )}
            >
              <Icon className="h-3.5 w-3.5 shrink-0" />
              {label}
            </button>
          ))}
        </div>
      </nav>

      <div className="min-w-0 max-w-4xl flex-1 space-y-12 pb-20">
        {/* ── OVERVIEW ─────────────────────────────────────────────────── */}
        <Section id="overview" title="Overview" icon={BookOpen}>
          <P>
            The <strong>GP Notes Extractor</strong> reads GP letters and quarterly investor reports (PDF) and produces
            one row per <strong>fund × portfolio company × quarter</strong>. Every row is matched to <em>your</em> fund
            and holding identifiers from your holdings database, so the output joins straight onto your own data.
          </P>
          <DocTable
            head={["Output", "What it is", "Comes from"]}
            rows={[
              [<strong>GP commentary</strong>, "The GP's narrative about the company, clipped verbatim", "Commentary extraction"],
              [<strong>Sentiment</strong>, "1–5 score (5 = strongly positive) with a one-sentence reason", "Sentiment scoring"],
              [<strong>Table data</strong>, "The company's rows from the report's tables, as markdown", "Table extraction"],
              [<strong>Fundamentals</strong>, "Normalized grid: revenue, EBITDA, margin, growth, net debt, leverage, EV", "Fundamentals step"],
              [<strong>Fund ownership %</strong>, "The fund's stake, when the report states it", "Fundamentals step"],
              [<strong>Holding status</strong>, "Current or fully realized, with the evidence", "Commentary extraction"],
              [<strong>Deal metrics</strong>, "Entry date, invested capital, proceeds, gross MOIC / IRR, exit date", "Commentary extraction"],
            ]}
          />
        </Section>

        {/* ── ARCHITECTURE ─────────────────────────────────────────────── */}
        <Section id="architecture" title="System architecture" icon={Workflow}>
          <P>
            One Python package (<Code>gp_notes/</Code>) does all the work. You drive it from this web app or from the{" "}
            <Code>gp-notes</Code> command line; both call the same pipeline. It reads PDFs from FactSet (or a folder),
            reference holdings from your database, and calls Claude for extraction and matching.
          </P>
          <DiagramCard title="Components">
            <div className="grid grid-cols-2 gap-3">
              <FlowBox tone="ink" label="Web app (this UI)" sub="React · served by gp-notes serve" />
              <FlowBox tone="ink" label="Command line" sub="gp-notes fetch / run / combine" />
            </div>
            <FlowArrow />
            <FlowBox tone="blue" label="FastAPI backend" sub="runs jobs one at a time · streams live progress" />
            <FlowArrow />
            <FlowBox
              tone="blue"
              label="gp_notes pipeline"
              sub="scope → fetch → parse → extract → match → consolidate → fundamentals → sentiment → write"
            />
            <div className="my-2 grid grid-cols-2 gap-3 md:grid-cols-4">
              <FlowBox tone="amber" label="FactSet API" sub="GP letter PDFs (or a local folder)" />
              <FlowBox tone="teal" label="Holdings database" sub="your funds & companies (read-only)" />
              <FlowBox tone="purple" label="Anthropic API" sub="Claude: extraction, matching, scoring" />
              <FlowBox tone="purple" label="LlamaParse" sub="PDF → markdown (or local Docling)" />
            </div>
            <FlowArrow />
            <div className="grid grid-cols-3 gap-3">
              <FlowBox tone="emerald" label="Files" sub="CSV + XLSX per document and combined" />
              <FlowBox tone="emerald" label="Cloud storage" sub="optional · Azure Blob or S3 mirror of PDFs, markdown & results" />
              <FlowBox tone="emerald" label="Results database" sub="optional table, can be the holdings DB" />
            </div>
            <Legend
              items={[
                { tone: "ink", label: "Entry points" },
                { tone: "blue", label: "This application" },
                { tone: "amber", label: "Document source" },
                { tone: "teal", label: "Your data" },
                { tone: "purple", label: "AI services" },
                { tone: "emerald", label: "Outputs" },
              ]}
            />
          </DiagramCard>
        </Section>

        {/* ── SETUP ────────────────────────────────────────────────────── */}
        <Section id="setup" title="Getting started" icon={Rocket}>
          <P>
            Everything is configured in <Link className="font-medium underline" to="/settings">Settings</Link>. A
            checklist on the Documents page tracks what's left. Each section has a <strong>Test</strong> button.
          </P>
          <DiagramCard title="First-time setup">
            <div className="grid grid-cols-1 items-center gap-2 md:grid-cols-[1fr_auto_1fr_auto_1fr_auto_1fr]">
              <FlowBox tone="purple" tag="1" label="API keys" sub="Anthropic (+ LlamaParse)" />
              <HArrow />
              <FlowBox tone="amber" tag="2" label="PDF source" sub="FactSet credentials + endpoint" />
              <HArrow />
              <FlowBox tone="teal" tag="3" label="Holdings" sub="DB URL + query, then Test & load" />
              <HArrow />
              <FlowBox tone="emerald" tag="4" label="Save" sub="checklist turns green" />
            </div>
          </DiagramCard>
          <Callout tone="emerald" title="Where things are stored">
            API keys and database URLs go to <Code>.env</Code> on this machine and are never shown again (only a
            masked preview). Everything else goes to <Code>config/settings.yaml</Code>, which refers to secrets as{" "}
            <Code>{"${ENV_VAR}"}</Code>.
          </Callout>
        </Section>

        {/* ── WORKFLOW ─────────────────────────────────────────────────── */}
        <Section id="workflow" title="Typical workflow" icon={ListChecks}>
          <DiagramCard>
            <div className="grid grid-cols-1 items-center gap-2 md:grid-cols-[1fr_auto_1fr_auto_1fr_auto_1fr_auto_1fr]">
              <FlowBox tone="amber" label="Fetch" sub="Documents → Fetch new" />
              <HArrow />
              <FlowBox tone="blue" label="Run" sub="select → Run extraction" />
              <HArrow />
              <FlowBox tone="blue" label="Watch" sub="Jobs: live stages + log" />
              <HArrow />
              <FlowBox tone="default" label="Review" sub="Results per document" />
              <HArrow />
              <FlowBox tone="emerald" label="Combine" sub="one deliverable" />
            </div>
          </DiagramCard>
          <Steps
            items={[
              { title: "Fetch documents", body: <>On <b>Documents → Fetch new</b>, pick a date range, list what FactSet has, and fetch. Fetched PDFs are cached; nothing is downloaded twice.</> },
              { title: "Run extraction", body: <>On <b>Documents → Downloaded</b>, select documents and click <b>Run extraction</b>. Change mode, parser or models under <b>Run settings</b> for one run.</> },
              { title: "Watch the job", body: <>The <b>Jobs</b> page shows each stage with progress and the live log. Batch API stages can queue for a few minutes; that's normal.</> },
              { title: "Review", body: <><b>Results</b> shows every document's rows. Check <Code>no_match</Code> rows (companies not in your holdings data).</> },
              { title: "Combine", body: <><b>Combine</b> merges the latest run of every document into <Code>output/combined_results.csv</Code> / <Code>.xlsx</Code> (and the results database, if enabled).</> },
            ]}
          />
        </Section>

        {/* ── PIPELINE ─────────────────────────────────────────────────── */}
        <Section id="pipeline" title="Extraction pipeline (one document)" icon={Activity}>
          <P>
            Each stage below appears in the Jobs stepper under the same name. Claude stages use the Anthropic{" "}
            <strong>Batch API</strong> (half price, some queueing) with prompt caching.
          </P>
          <DiagramCard>
            <div className="mx-auto max-w-2xl">
              <FlowColumn>
                {[
                  <FlowBox key="s" tone="teal" label="Fund scope" sub="which funds is this document about? (see Fund scoping) · no fund → skipped before any cost" className="w-96" />,
                  <FlowBox key="f" tone="amber" label="Fetch" sub="FactSet → data/pdfs/ (skipped when already downloaded)" className="w-80" />,
                  <FlowBox key="p" tone="blue" label="Parse PDF → markdown" sub="LlamaParse (hosted) or Docling (local) · cached beside the PDF" className="w-96" />,
                  <FlowBox key="r" tone="purple" label="Section routing" sub="drop LP capital-account statements, capital calls, distribution notices" className="w-96" />,
                  <ParallelLanes
                    key="x"
                    title="Run at the same time"
                    lanes={[
                      {
                        heading: "Commentary",
                        tone: "purple",
                        steps: [
                          { label: "Extract commentary", sub: "~50k-char chunks · two passes merged · verbatim GP narrative, status, deal metrics" },
                          { label: "Match", sub: "each company → fund + holding" },
                        ],
                      },
                      {
                        heading: "Tables",
                        tone: "purple",
                        steps: [
                          { label: "Extract tables", sub: "40k-char page-aligned chunks · row-count guard retries short chunks" },
                          { label: "Match", sub: "same matching logic" },
                        ],
                      },
                    ]}
                  />,
                  <FlowBox key="c" tone="emerald" label="Consolidate" sub="tables merged onto commentary rows · one row per (fund, holding, date)" className="w-96" />,
                  <FlowBox key="fu" tone="emerald" label="Fundamentals" sub="normalized financials grid + ownership % · every figure verified verbatim" className="w-96" />,
                  <FlowBox key="se" tone="emerald" label="Sentiment" sub="1–5 + reason (commentary runs only)" className="w-80" />,
                  <FlowBox key="w" tone="ink" label="Write" sub="CSV / XLSX in output/runs/ · optional DB table · run log" className="w-80" />,
                ]}
              </FlowColumn>
              <LoopBack label="Matches are cached" sub="output/cache/name_mapping.json & fund_mapping.json, reused by every later run" />
              <LoopBack label="With cloud storage" sub="PDFs and markdown are uploaded as soon as they exist, results at the end; anything missing locally is pulled back" />
            </div>
            <Legend
              items={[
                { tone: "amber", label: "Source" },
                { tone: "teal", label: "Uses your holdings" },
                { tone: "blue", label: "Parsing" },
                { tone: "purple", label: "Claude extraction" },
                { tone: "emerald", label: "Post-processing" },
              ]}
            />
          </DiagramCard>
          <Callout title="Report date">
            A letter's filename often carries the <em>issue</em> quarter while the body reports the prior quarter-end.
            The extractors receive three signals (filename date, most common heading date, body scan) and date each
            section by what it reports on. Each date is then snapped to the nearest valuation date in your holdings data.
          </Callout>
        </Section>

        {/* ── SCOPE ────────────────────────────────────────────────────── */}
        <Section id="scope" title="Fund scoping" icon={ScanSearch}>
          <P>
            Before extracting, the pipeline narrows your holdings to the funds the document covers. A short, relevant list
            makes both extraction and matching more accurate. The first rule that succeeds wins.
          </P>
          <DiagramCard>
            <div className="mx-auto max-w-xl">
              <FlowColumn labels={["not provided", "not provided / no match", "no alias", "not found", "unsure", "no acronym match"]}>
                {[
                  <FlowBox key="1" tone="teal" tag="1" label="Fund ids from the source" sub="scope = exactly those funds" className="w-full" />,
                  <FlowBox key="2" tone="teal" tag="2" label="Fund name from the source" sub="e.g. FactSet's entity tag → fund-name match → scope = that one fund" className="w-full" />,
                  <FlowBox key="3" tag="3" label="Alias in Settings" sub="filename token → fund-name prefix (renamed funds)" className="w-full" />,
                  <FlowBox key="4" tag="4" label="GP name in the filename" sub={'"Example Capital Partners Q2.pdf" → every fund starting "Example"'} className="w-full" />,
                  <FlowBox key="5" tone="purple" tag="5" label="Claude picks the fund family" sub="from the filename and your fund list" className="w-full" />,
                  <FlowBox key="6" tag="6" label="Acronym" sub={'"ASDLF II" → "Ares Senior Direct Lending Fund"'} className="w-full" />,
                  <FlowBox key="7" tone="red" label="Skipped" sub="no cost incurred · retried once at the end of a batch" className="w-72" />,
                ]}
              </FlowColumn>
            </div>
          </DiagramCard>
          <Callout tone="amber" title="If documents are skipped">
            Map FactSet's fund field (<i>Settings → PDF source → Field mapping → Fund name</i>), add an alias under{" "}
            <i>Pipeline defaults</i>, or make sure the fund names in your holdings data match how GPs name them.
          </Callout>
        </Section>

        {/* ── MATCHING ─────────────────────────────────────────────────── */}
        <Section id="matching" title="Matching logic" icon={GitCompareArrows}>
          <P>
            Every company the extractors find becomes one row, matched in two steps: first the <strong>fund</strong>,
            then the <strong>holding inside that fund</strong>.
          </P>
          <DiagramCard title="Step 1 · which fund?">
            <Branches
              question="Does the extracted item name a fund?"
              options={[
                { when: "yes", label: "Resolve the fund name", sub: "cache → exact (ignoring L.P./LLC) → manager shortcut (\"Fund V\") → Claude", tone: "teal" },
                { when: "no, filename names one", label: "Use the filename's fund", sub: "soft hint: if the company isn't there, fall through", tone: "default" },
                { when: "no context", label: "Search all in-scope funds", sub: "best fuzzy match across funds, then one Claude call", tone: "purple" },
              ]}
            />
          </DiagramCard>
          <DiagramCard title="Step 2 · which holding? (inside the chosen fund)">
            <div className="mx-auto max-w-xl">
              <FlowColumn labels={["miss", "no exact match", "below 86", "not confident"]}>
                {[
                  <FlowBox key="c" tone="emerald" label="Cache" sub="output/cache/name_mapping.json, keyed by (name, fund)" className="w-full" />,
                  <FlowBox key="e" tone="blue" label="Exact" sub="after removing Inc / LLC / Ltd / Holdings… suffixes" className="w-full" />,
                  <FlowBox key="f" tone="blue" label="Fuzzy" sub="rapidfuzz token-sort ratio ≥ 86" className="w-full" />,
                  <FlowBox key="cl" tone="purple" label="Claude" sub="recognizes rebrands, subsidiaries, DBA names · 240s ceiling" className="w-full" />,
                  <FlowBox key="n" tone="red" label="no_match" sub="row kept with its commentary and fund, for review" className="w-72" />,
                ]}
              </FlowColumn>
              <LoopBack label="Successful matches are cached" sub="no-matches are not, so a company added to your DB later is picked up" />
            </div>
          </DiagramCard>
          <Callout tone="amber" title="Why matching stays inside the named fund">
            If the letter says a company belongs to Fund IV, it is never matched to a same-named company in another
            fund. When Fund IV doesn't hold it, the row stays <Code>no_match</Code> but keeps Fund IV, so you can see
            what was found.
          </Callout>
        </Section>

        {/* ── CONSOLIDATE ──────────────────────────────────────────────── */}
        <Section id="consolidate" title="Consolidate, fundamentals & sentiment" icon={Sigma}>
          <DiagramCard>
            <div className="grid gap-4 md:grid-cols-3">
              <FlowColumn>
                {[
                  <FlowBox key="a" tone="purple" label="Commentary rows" className="w-full" />,
                  <FlowBox key="b" tone="emerald" label="Consolidate" sub="table rows merge onto commentary (same fund, holding, date) · overlapping commentary merged by Claude · status by vote" className="w-full" />,
                ]}
              </FlowColumn>
              <FlowColumn>
                {[
                  <FlowBox key="a" tone="default" label="Table data + commentary" className="w-full" />,
                  <FlowBox key="b" tone="emerald" label="Fundamentals" sub="Claude lifts raw figures; each must appear verbatim in the source or it's dropped; Python computes every ratio" className="w-full" />,
                ]}
              </FlowColumn>
              <FlowColumn>
                {[
                  <FlowBox key="a" tone="default" label="Consolidated commentary" className="w-full" />,
                  <FlowBox key="b" tone="emerald" label="Sentiment" sub="5 strongly positive · 3 neutral · 1 strongly negative, with a reason" className="w-full" />,
                ]}
              </FlowColumn>
            </div>
          </DiagramCard>
          <pre className="card overflow-x-auto p-4 font-mono text-[11.5px] leading-relaxed text-ink-700">{`| Metric          | Current (LTM 2026-06-30) | Prior Year (LTM 2025-06-30) |
| Revenue         | 412,300,000              | 358,900,000                 |
| EBITDA          | 88,100,000               | 71,400,000                  |
| EBITDA Margin   | 21.4%                    | 19.9%                       |
| Net Leverage    | 3.5x                     | 4.2x                        |
| Revenue Growth  | 14.9%                    | —                           |`}</pre>
          <P>Example of a <Code>Fundamentals</Code> cell. The rows are the same for every company, so the column is comparable across the book.</P>
        </Section>

        {/* ── COMBINE ──────────────────────────────────────────────────── */}
        <Section id="combine" title="Combine" icon={Layers}>
          <DiagramCard>
            <div className="mx-auto max-w-xl">
              <FlowColumn>
                {[
                  <FlowBox key="a" label="Every *_results_consolidated.csv" sub="output/runs/" className="w-full" />,
                  <FlowBox key="b" tone="blue" label="Keep the latest run of each document" sub="re-running a PDF replaces its earlier rows" className="w-full" />,
                  <FlowBox key="c" tone="blue" label="Merge the same holding-quarter across documents" sub="strongest sentiment wins · commentaries joined · filenames listed" className="w-full" />,
                  <FlowBox key="d" tone="amber" label="Validation" sub="VALIDATION_STATUS flags implausible MOIC / IRR / dates" className="w-full" />,
                  <FlowBox key="e" tone="ink" label="combined_results.csv + .xlsx" sub="+ results database table if enabled" className="w-full" />,
                ]}
              </FlowColumn>
            </div>
          </DiagramCard>
        </Section>

        {/* ── PAGES ────────────────────────────────────────────────────── */}
        <Section id="pages" title="Page-by-page guide" icon={LayoutDashboard}>
          <DocTable
            head={["Page", "Use it to"]}
            rows={[
              [<b>Documents</b>, "Fetch new PDFs from the source (Fetch new) and run extraction on downloaded ones (Downloaded). Run settings apply to one run."],
              [<b>Jobs</b>, "Watch runs, fetches and combines live: stage stepper, progress, extracted items and the log."],
              [<b>Results</b>, "Browse each document's consolidated rows and the combined file; download CSV / XLSX."],
              [<b>Combine</b>, "Build the combined deliverable (optionally write it to the results database)."],
              [<b>Holdings & mappings</b>, "Search your holdings data, reload it from the database, and see learned name/fund matches."],
              [<b>Run logs</b>, "Every run's models, row counts, match summary, timings and errors."],
              [<b>Settings</b>, "API keys, PDF source, holdings database, pipeline defaults and output, each with a Test button."],
            ]}
          />
        </Section>

        {/* ── OUTPUTS ──────────────────────────────────────────────────── */}
        <Section id="outputs" title="Outputs & columns" icon={Columns3}>
          <DocTable
            head={["Column", "Meaning"]}
            rows={[
              [<Code>ASSET_GUID</Code>, "Matched fund (your id); ASSET is its name"],
              [<Code>HOLDING_GUID</Code>, "Matched holding (your id); blank when no_match"],
              [<Code>ENTITY_GUID</Code>, "Your company id, if your holdings query returns one"],
              [<Code>GP Letter Date</Code>, "Quarter-end the commentary reports on"],
              [<Code>GP Clipped Commentary</Code>, "The GP's narrative, verbatim"],
              [<Code>Sentiment</Code>, "1–5 with Sentiment Reason"],
              [<Code>Table Data</Code>, "Source table rows (markdown), one ### section per table"],
              [<Code>Fundamentals</Code>, "Normalized financials grid; Fund Ownership % alongside"],
              [<Code>Holding Status</Code>, "current / fully_realized / unknown, with the reason"],
              [<Code>MATCH_TYPE</Code>, "cached · exact · fuzzy · claude · no_match (with MATCH_SCORE)"],
              [<Code>HOLDING_NAME_EXTRACTED</Code>, "Company name exactly as written in the PDF"],
              [<Code>PDF_FILENAME</Code>, "Source document(s); combined rows may list several"],
              [<Code>VALIDATION_STATUS</Code>, "Combined file only: ok or the failed checks"],
            ]}
          />
          <Callout title="Reviewing quality">
            Filter <Code>MATCH_TYPE = no_match</Code> for companies not in your holdings data, and{" "}
            <Code>VALIDATION_STATUS ≠ ok</Code> for implausible values. Run logs list table chunks that stayed short
            after a retry (<Code>still_short_chunks</Code>), which are worth a spot-check.
          </Callout>
        </Section>

        {/* ── FILES ────────────────────────────────────────────────────── */}
        <Section id="files" title="Files & folders" icon={FolderTree}>
          <pre className="card overflow-x-auto p-4 font-mono text-[12px] leading-relaxed text-ink-700">{`data/pdfs/
├── <document>.pdf                      fetched PDF
├── <document>.llamaparse.md            parsed markdown (cache; .md for Docling)
└── manifest.json                       source metadata (fund name, date)
output/
├── runs/
│   ├── <doc>_<ts>_results.csv          raw matched items (audit)
│   ├── <doc>_<ts>_results_consolidated.csv / .xlsx
│   └── <doc>_<ts>_results_run.json     run summary
├── combined_results.csv / .xlsx        THE DELIVERABLE
├── cache/name_mapping.json             learned company matches (editable)
├── cache/fund_mapping.json             learned fund matches
├── run_logs/*.json                     one per run
└── jobs/<id>/                          web-app job status + log
config/settings.yaml                    configuration (no secrets)
(cloud storage, optional)               the same data/ and output/ layout under <prefix>/ in your
                                        Azure container or S3 bucket
.env                                    API keys and database URLs`}</pre>
        </Section>

        {/* ── CONFIG ───────────────────────────────────────────────────── */}
        <Section id="config" title="Configuration reference" icon={Settings2}>
          <DocTable
            head={["Setting", "Where", "Guide"]}
            rows={[
              ["Anthropic / LlamaParse keys", "Settings → API keys", <Code>docs/configuration.md</Code>],
              ["FactSet credentials, endpoint, field mapping", "Settings → PDF source", <Code>docs/factset.md</Code>],
              ["Holdings DB URL + query (5 required columns)", "Settings → Holdings database", <Code>docs/holdings_database.md</Code>],
              ["Mode, parser, models, aliases", "Settings → Pipeline defaults", <Code>docs/pipeline.md</Code>],
              ["Azure Blob / S3 file storage", "Settings → File storage", <Code>docs/storage.md</Code>],
              ["Excel files, results database", "Settings → Output", <Code>docs/outputs.md</Code>],
              ["Diagrams of every flow (Mermaid)", "repository", <Code>docs/architecture.md</Code>],
            ]}
          />
        </Section>

        {/* ── FAQ ──────────────────────────────────────────────────────── */}
        <Section id="faq" title="Troubleshooting" icon={AlertTriangle}>
          <DocTable
            head={["Symptom", "Likely cause / fix"]}
            rows={[
              ["Document skipped: could not identify the fund", "Map FactSet's fund field, add an alias, or align fund names in your holdings data (see Fund scoping)."],
              ["FactSet 401 / 403", "Wrong USERNAME-SERIAL or key, the key is IP-restricted, or the account isn't entitled to that API."],
              ["0 documents listed", "Check Results path, the date parameters and filters in Settings → PDF source; use Test connection."],
              ["Few or no table rows", "Usually a wrong fund scope (check the run log). Dense tables parse best with LlamaParse, agentic tier."],
              ["Many no_match rows", "Companies missing from your holdings query, or naming differences; add aliases in name_mapping.json."],
              ["A wrong match keeps coming back", "It's cached: delete its entry from output/cache/name_mapping.json (or fund_mapping.json) and re-run."],
              ["A stage sits at 'waiting'", "Batch API queueing; minutes are normal, longer under load."],
              ["Storage test fails", "Azure: check the connection string, or the identity's Storage Blob Data Contributor role. S3: check the bucket, region and the identity's Get/Put/List permissions."],
              ["Files from another machine don't appear", "They are pulled on demand; run gp-notes sync --down to fetch everything at once."],
            ]}
          />
        </Section>
      </div>
    </div>
  );
}

function HArrow() {
  return (
    <svg width="22" height="12" viewBox="0 0 22 12" className="mx-auto hidden shrink-0 text-ink-400 md:block" aria-hidden>
      <line x1="0" y1="6" x2="16" y2="6" stroke="currentColor" strokeWidth="1.5" />
      <path d="M15 1.5 L21 6 L15 10.5" fill="none" stroke="currentColor" strokeWidth="1.5" />
    </svg>
  );
}
