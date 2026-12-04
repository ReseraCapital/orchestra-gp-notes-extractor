// Settings: API keys and every option in config/settings.yaml, editable in place.
//
// Secrets go to .env (never displayed again, only "set" + a masked preview).
// Everything else goes to settings.yaml. One "Save changes" bar saves both.
import { useEffect, useMemo, useState } from "react";
import { useLocation } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import {
  Building2,
  Cloud,
  Cpu,
  Database,
  FileCode2,
  FileInput,
  HardDriveDownload,
  KeyRound,
  Loader2,
  RotateCcw,
  Save,
  Settings2,
} from "lucide-react";
import { errorMessage, getConfig, getRawSettings, saveRawSettings, saveSecrets, saveSettings } from "../api/client";
import {
  Collapsible,
  Field,
  KeyValueEditor,
  Section,
  SecretInput,
  Segmented,
  SelectInput,
  TestButton,
  TextArea,
  TextInput,
  Toggle,
} from "../components/Form";
import type { ConfigResponse } from "../types";
import { cn } from "../lib/cn";

type Draft = Record<string, any>;
type SecretDrafts = Record<string, string | null | undefined>;

const NAV = [
  { id: "api", label: "API keys", icon: KeyRound },
  { id: "source", label: "PDF source", icon: FileInput },
  { id: "holdings", label: "Holdings database", icon: Database },
  { id: "storage", label: "File storage", icon: Cloud },
  { id: "pipeline", label: "Pipeline defaults", icon: Cpu },
  { id: "output", label: "Output", icon: HardDriveDownload },
  { id: "general", label: "General", icon: Building2 },
  { id: "advanced", label: "Advanced (YAML)", icon: FileCode2 },
];

// ── path helpers on a plain JSON object ───────────────────────────────────────
function getIn(obj: any, path: string): any {
  return path.split(".").reduce((o, k) => (o == null ? undefined : o[k]), obj);
}
function setIn(obj: any, path: string, value: any): any {
  const [head, ...rest] = path.split(".");
  const base = obj && typeof obj === "object" ? obj : {};
  return { ...base, [head]: rest.length ? setIn(base[head], rest.join("."), value) : value };
}
const csv = (v: any): string => (Array.isArray(v) ? v.join(", ") : "");
const fromCsv = (s: string): string[] =>
  s
    .split(",")
    .map(x => x.trim())
    .filter(Boolean);

export default function Settings() {
  const queryClient = useQueryClient();
  const { data: cfg, isLoading, error } = useQuery({ queryKey: ["config"], queryFn: getConfig });
  const [draft, setDraft] = useState<Draft | null>(null);
  const [secrets, setSecrets] = useState<SecretDrafts>({});
  const [saving, setSaving] = useState(false);
  const [active, setActive] = useState("api");

  const location = useLocation();

  useEffect(() => {
    if (cfg && draft === null) setDraft(structuredClone(cfg.settings));
  }, [cfg, draft]);

  // Deep links such as /settings#holdings (from the setup checklist).
  const ready = !!draft;
  useEffect(() => {
    const id = location.hash.replace("#", "");
    if (ready && id) setTimeout(() => document.getElementById(id)?.scrollIntoView({ block: "start" }), 100);
  }, [ready, location.hash]);

  // Highlight the section in view.
  useEffect(() => {
    const scroller = document.getElementById("main-scroll");
    if (!scroller) return;
    const onScroll = () => {
      let current = NAV[0].id;
      for (const { id } of NAV) {
        const el = document.getElementById(id);
        if (el && el.getBoundingClientRect().top - scroller.getBoundingClientRect().top < 140) current = id;
      }
      setActive(current);
    };
    scroller.addEventListener("scroll", onScroll);
    return () => scroller.removeEventListener("scroll", onScroll);
  }, []);

  const settingsDirty = useMemo(
    () => !!cfg && !!draft && JSON.stringify(cfg.settings) !== JSON.stringify(draft),
    [cfg, draft],
  );
  const secretsDirty = Object.values(secrets).some(v => v !== undefined);
  const dirty = settingsDirty || secretsDirty || (cfg ? !cfg.exists : false);

  if (isLoading || !draft || !cfg) {
    return error ? <div className="card p-6 text-red-700">{errorMessage(error)}</div> : <div className="skeleton h-64" />;
  }

  const get = (path: string) => getIn(draft, path);
  const set = (path: string, value: any) => setDraft(d => setIn(d, path, value));
  const secret = (key: string) => cfg.secrets.find(s => s.key === key);
  const secretProps = (key: string) => ({
    secret: secret(key),
    draft: secrets[key],
    onDraft: (v: string | null | undefined) => setSecrets(s => ({ ...s, [key]: v })),
  });

  /** Save pending secrets + settings. Returns false if saving failed. */
  const save = async (): Promise<boolean> => {
    setSaving(true);
    try {
      const pending = Object.fromEntries(Object.entries(secrets).filter(([, v]) => v !== undefined)) as Record<
        string,
        string | null
      >;
      if (Object.keys(pending).length) await saveSecrets(pending);
      if (settingsDirty || !cfg.exists) await saveSettings(draft);
      setSecrets({});
      const fresh = await queryClient.fetchQuery({ queryKey: ["config"], queryFn: getConfig });
      setDraft(structuredClone(fresh.settings));
      queryClient.invalidateQueries();
      toast.success("Settings saved");
      return true;
    } catch (e) {
      toast.error(errorMessage(e));
      return false;
    } finally {
      setSaving(false);
    }
  };
  const saveIfDirty = async () => (dirty ? save() : true);
  const discard = () => {
    setDraft(structuredClone(cfg.settings));
    setSecrets({});
  };

  const sourceType = get("source.type") ?? "local";
  const authMethod = get("source.factset.auth.method") ?? "api_key";
  const holdingsType = get("holdings.type") ?? "csv";
  const storageType = get("storage.type") ?? "local";
  const parser = get("pipeline.parser") ?? "llamaparse";
  const dbEnabled = !!get("output.database.enabled");
  const modelOptions = (dflt: string) => [
    { value: "", label: `Default (${dflt})` },
    ...cfg.choices.models.map(m => ({ value: m, label: m })),
  ];

  return (
    <div className="mx-auto flex max-w-6xl gap-8 pb-24">
      {/* Section nav */}
      <nav className="sticky top-0 hidden h-fit w-52 shrink-0 space-y-0.5 lg:block">
        <div className="mb-3 px-3 text-xs font-semibold uppercase tracking-wider text-ink-400">Settings</div>
        {NAV.map(({ id, label, icon: Icon }) => (
          <a
            key={id}
            href={`#${id}`}
            onClick={e => {
              e.preventDefault();
              document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });
            }}
            className={cn(
              "flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition",
              active === id ? "bg-white font-medium text-ink-900 shadow-sm" : "text-ink-500 hover:text-ink-800",
            )}
          >
            <Icon className="h-4 w-4" /> {label}
          </a>
        ))}
        <div className="mt-4 space-y-1 border-t border-ink-200 px-3 pt-4 text-[11px] leading-relaxed text-ink-400">
          <div className="truncate" title={cfg.settings_path}>
            Settings: <span className="font-mono">{shortPath(cfg.settings_path)}</span>
          </div>
          <div className="truncate" title={cfg.env_path}>
            Secrets: <span className="font-mono">{shortPath(cfg.env_path)}</span>
          </div>
        </div>
      </nav>

      <div className="min-w-0 flex-1 space-y-6">
        {!cfg.exists && (
          <div className="card flex items-start gap-3 border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
            <Settings2 className="mt-0.5 h-5 w-5 shrink-0" />
            <div>
              <div className="font-semibold">First-time setup</div>
              These are the example defaults. Fill in each section, then <b>Save changes</b> to create your
              settings file.
            </div>
          </div>
        )}

        {/* ── API keys ─────────────────────────────────────────────────── */}
        <Section
          id="api"
          title="API keys"
          description="Stored in the .env file on this machine. A saved key is never shown again, only a masked preview."
        >
          <SecretInput {...secretProps("ANTHROPIC_API_KEY")} placeholder="sk-ant-…" />
          <TestButton target="anthropic" beforeTest={saveIfDirty} label="Test Anthropic key" />
          <div className="border-t border-ink-100" />
          <SecretInput {...secretProps("LLAMA_CLOUD_API_KEY")} placeholder="llx-…" />
          {parser !== "llamaparse" && (
            <p className="-mt-3 text-xs text-ink-500">Not needed while the parser is Docling (Pipeline defaults).</p>
          )}
        </Section>

        {/* ── PDF source ───────────────────────────────────────────────── */}
        <Section id="source" title="PDF source" description="Where GP letters and investor reports come from.">
          <Segmented
            value={sourceType}
            onChange={v => set("source.type", v)}
            options={[
              { value: "factset", label: "FactSet API", hint: "Fetch documents from FactSet" },
              { value: "local", label: "Local folder", hint: "PDFs on this machine or a network share" },
            ]}
          />

          {sourceType === "local" ? (
            <Field label="Folder" help="Scanned recursively for .pdf files.">
              <TextInput
                mono
                value={get("source.local.directory")}
                onChange={v => set("source.local.directory", v)}
                placeholder="/path/to/gp_letters"
              />
            </Field>
          ) : (
            <div className="space-y-5">
              <Field label="Authentication">
                <Segmented
                  value={authMethod}
                  onChange={v => set("source.factset.auth.method", v)}
                  options={[
                    { value: "api_key", label: "API key", hint: "USERNAME-SERIAL + key" },
                    { value: "oauth", label: "OAuth 2.0", hint: "Confidential client config file" },
                  ]}
                />
              </Field>
              {authMethod === "api_key" ? (
                <div className="grid gap-5 md:grid-cols-2">
                  <SecretInput {...secretProps("FACTSET_USERNAME")} placeholder="MYFIRM-123456" />
                  <SecretInput {...secretProps("FACTSET_API_KEY")} />
                </div>
              ) : (
                <SecretInput {...secretProps("FACTSET_OAUTH_CONFIG")} placeholder="/secure/path/app-config.json" />
              )}

              <div className="grid gap-5 md:grid-cols-[1fr_8rem]">
                <Field label="Base URL">
                  <TextInput mono value={get("source.factset.base_url")} onChange={v => set("source.factset.base_url", v)} />
                </Field>
                <Field label="Timeout (s)">
                  <TextInput
                    type="number"
                    value={get("source.factset.timeout_seconds")}
                    onChange={v => set("source.factset.timeout_seconds", v === "" ? null : Number(v))}
                  />
                </Field>
              </div>

              <div className="rounded-lg bg-ink-50 p-4">
                <div className="mb-3 text-sm font-semibold text-ink-800">Search endpoint</div>
                <div className="space-y-4">
                  <div className="grid gap-4 md:grid-cols-[7rem_1fr]">
                    <Field label="Method">
                      <SelectInput
                        value={get("source.factset.search.method") ?? "GET"}
                        onChange={v => set("source.factset.search.method", v)}
                        options={["GET", "POST"]}
                      />
                    </Field>
                    <Field label="Path" help="From your FactSet entitlement; see docs/factset.md.">
                      <TextInput
                        mono
                        value={get("source.factset.search.path")}
                        onChange={v => set("source.factset.search.path", v)}
                        placeholder="/<product>/v1/<search-endpoint>"
                      />
                    </Field>
                  </div>
                  <Field label="Query parameters" help="{since} and {until} are filled from the date range you pick.">
                    <KeyValueEditor
                      value={get("source.factset.search.params")}
                      onChange={v => set("source.factset.search.params", v)}
                      keyPlaceholder="parameter"
                      valuePlaceholder="value or {since}"
                    />
                  </Field>
                  <div className="grid gap-4 md:grid-cols-2">
                    <Field label="Results path" help='Where the list sits in the JSON, e.g. "data".'>
                      <TextInput
                        mono
                        value={get("source.factset.search.results_path")}
                        onChange={v => set("source.factset.search.results_path", v)}
                      />
                    </Field>
                    <Field label="Default start date" help="Used when no date is given.">
                      <TextInput
                        type="date"
                        value={get("source.factset.search.default_since")}
                        onChange={v => set("source.factset.search.default_since", v)}
                      />
                    </Field>
                  </div>
                  <Collapsible title="Pagination">
                    <div className="grid gap-4 md:grid-cols-2">
                      <Field label="Type">
                        <SelectInput
                          value={get("source.factset.search.pagination.type") ?? "offset"}
                          onChange={v => set("source.factset.search.pagination.type", v)}
                          options={["offset", "next_link", "none"]}
                        />
                      </Field>
                      <Field label="Page size">
                        <TextInput
                          type="number"
                          value={get("source.factset.search.pagination.page_size")}
                          onChange={v => set("source.factset.search.pagination.page_size", Number(v) || 100)}
                        />
                      </Field>
                      <Field label="Offset parameter">
                        <TextInput
                          mono
                          value={get("source.factset.search.pagination.offset_param")}
                          onChange={v => set("source.factset.search.pagination.offset_param", v)}
                        />
                      </Field>
                      <Field label="Limit parameter">
                        <TextInput
                          mono
                          value={get("source.factset.search.pagination.limit_param")}
                          onChange={v => set("source.factset.search.pagination.limit_param", v)}
                        />
                      </Field>
                      <Field label="Next-link path" help="Only for type next_link.">
                        <TextInput
                          mono
                          value={get("source.factset.search.pagination.next_path")}
                          onChange={v => set("source.factset.search.pagination.next_path", v || undefined)}
                        />
                      </Field>
                    </div>
                  </Collapsible>
                </div>
              </div>

              <div className="rounded-lg bg-ink-50 p-4">
                <div className="mb-1 text-sm font-semibold text-ink-800">Field mapping</div>
                <p className="mb-3 text-xs text-ink-500">
                  Dotted paths into one search result. Only <b>Document id</b> is required; a fund name lets the
                  pipeline scope each document to the right fund.
                </p>
                <div className="grid gap-4 md:grid-cols-2">
                  {[
                    ["id", "Document id"],
                    ["title", "Title"],
                    ["filename", "File name"],
                    ["date", "Date"],
                    ["fund_name", "Fund name"],
                    ["manager", "Manager"],
                  ].map(([k, label]) => (
                    <Field key={k} label={label}>
                      <TextInput
                        mono
                        value={get(`source.factset.fields.${k}`)}
                        onChange={v => set(`source.factset.fields.${k}`, v)}
                      />
                    </Field>
                  ))}
                </div>
              </div>

              <div className="rounded-lg bg-ink-50 p-4">
                <div className="mb-3 text-sm font-semibold text-ink-800">Download</div>
                <div className="grid gap-4 md:grid-cols-2">
                  <Field label="Download path template" help="{id} is the document id.">
                    <TextInput
                      mono
                      value={get("source.factset.download.path")}
                      onChange={v => set("source.factset.download.path", v)}
                    />
                  </Field>
                  <Field label="…or a link field in each result" help="Dotted path; leave blank to use the template.">
                    <TextInput
                      mono
                      value={get("source.factset.fields.download_url")}
                      onChange={v => set("source.factset.fields.download_url", v)}
                    />
                  </Field>
                </div>
              </div>

              <Collapsible title="Filters (optional)">
                <Field label="Keep titles containing any of" help="Comma-separated, case-insensitive.">
                  <TextInput
                    value={csv(get("source.factset.filters.title_contains_any"))}
                    onChange={v => set("source.factset.filters.title_contains_any", fromCsv(v))}
                    placeholder="quarterly report, investor letter"
                  />
                </Field>
                <Field label="Skip titles containing any of">
                  <TextInput
                    value={csv(get("source.factset.filters.title_excludes_any"))}
                    onChange={v => set("source.factset.filters.title_excludes_any", fromCsv(v))}
                    placeholder="capital call, distribution notice, k-1"
                  />
                </Field>
              </Collapsible>
            </div>
          )}
          <TestButton
            target="source"
            beforeTest={saveIfDirty}
            label={sourceType === "factset" ? "Test FactSet connection" : "Test folder"}
          />
        </Section>

        {/* ── Holdings ─────────────────────────────────────────────────── */}
        <Section
          id="holdings"
          title="Holdings database"
          description="The funds and portfolio companies every extracted row is matched against."
        >
          <Segmented
            value={holdingsType}
            onChange={v => set("holdings.type", v)}
            options={[
              { value: "sql", label: "SQL database", hint: "SQL Server, Postgres, Snowflake, Oracle…" },
              { value: "csv", label: "CSV / Excel file", hint: "Good for trials" },
            ]}
          />
          <div className="rounded-lg border border-blue-100 bg-blue-50/60 p-3 text-xs leading-relaxed text-blue-900">
            Must return <b>ASSET_GUID</b> (fund id), <b>ASSET</b> (fund name), <b>HOLDING_GUID</b> (position id),{" "}
            <b>HOLDING</b> (company name) and <b>VALUATION_DATE</b>. Optional: ENTITY_GUID, SOURCE_TABLE. Alias them in
            SQL, or map your own column names below.
          </div>
          {holdingsType === "sql" ? (
            <>
              <SecretInput
                {...secretProps("HOLDINGS_DB_URL")}
                placeholder="mssql+pyodbc://user:pass@host/db?driver=ODBC+Driver+18+for+SQL+Server"
              />
              <Field label="Query" help="Runs once when the app starts a job (and on reload).">
                <TextArea value={get("holdings.sql.query")} onChange={v => set("holdings.sql.query", v)} rows={9} />
              </Field>
            </>
          ) : (
            <Field label="File path" help="CSV or .xlsx.">
              <TextInput mono value={get("holdings.csv.path")} onChange={v => set("holdings.csv.path", v)} />
            </Field>
          )}
          <Collapsible title="Column mapping (optional)">
            <KeyValueEditor
              value={get("holdings.columns")}
              onChange={v => set("holdings.columns", v)}
              keyPlaceholder="your column (e.g. FUND_ID)"
              valuePlaceholder="ASSET_GUID"
            />
          </Collapsible>
          <TestButton target="holdings" beforeTest={saveIfDirty} label="Test & load holdings" />
        </Section>

        {/* ── Storage ──────────────────────────────────────────────────── */}
        <Section
          id="storage"
          title="File storage"
          description="Where PDFs, parsed markdown and results are kept. With cloud storage, this machine keeps a working copy and everything is mirrored to your container or bucket, so another machine (or a fresh server) picks up where this one left off."
        >
          <Segmented
            value={storageType}
            onChange={v => set("storage.type", v)}
            options={[
              { value: "local", label: "This machine", hint: "data/ and output/ folders only" },
              { value: "azure", label: "Azure Blob", hint: "Storage account container" },
              { value: "s3", label: "Amazon S3", hint: "Or S3-compatible (MinIO, R2)" },
            ]}
          />
          {storageType !== "local" && (
            <>
              <Field
                label="Folder prefix"
                help={
                  <>
                    Everything is stored under this path, mirroring the local folders, e.g.{" "}
                    <span className="font-mono">{(get("storage.prefix") || "gp-notes").replace(/\/$/, "")}/data/pdfs/…</span>{" "}
                    and <span className="font-mono">…/output/runs/…</span>
                  </>
                }
              >
                <TextInput mono value={get("storage.prefix")} onChange={v => set("storage.prefix", v)} placeholder="gp-notes" />
              </Field>
              {storageType === "azure" ? (
                <div className="space-y-5 rounded-lg bg-ink-50 p-4">
                  <div className="grid gap-4 md:grid-cols-2">
                    <Field label="Container">
                      <TextInput mono value={get("storage.azure.container")} onChange={v => set("storage.azure.container", v)} placeholder="gp-notes" />
                    </Field>
                    <Field label="Account URL" help="Used with az login / managed identity when no connection string is set.">
                      <TextInput
                        mono
                        value={get("storage.azure.account_url")}
                        onChange={v => set("storage.azure.account_url", v)}
                        placeholder="https://<account>.blob.core.windows.net"
                      />
                    </Field>
                  </div>
                  <SecretInput {...secretProps("AZURE_STORAGE_CONNECTION_STRING")} placeholder="DefaultEndpointsProtocol=https;AccountName=…" />
                </div>
              ) : (
                <div className="space-y-5 rounded-lg bg-ink-50 p-4">
                  <div className="grid gap-4 md:grid-cols-3">
                    <Field label="Bucket">
                      <TextInput mono value={get("storage.s3.bucket")} onChange={v => set("storage.s3.bucket", v)} />
                    </Field>
                    <Field label="Region">
                      <TextInput mono value={get("storage.s3.region")} onChange={v => set("storage.s3.region", v)} placeholder="us-east-1" />
                    </Field>
                    <Field label="Endpoint URL" help="Only for S3-compatible stores.">
                      <TextInput mono value={get("storage.s3.endpoint_url")} onChange={v => set("storage.s3.endpoint_url", v)} />
                    </Field>
                  </div>
                  <div className="grid gap-5 md:grid-cols-2">
                    <SecretInput {...secretProps("AWS_ACCESS_KEY_ID")} />
                    <SecretInput {...secretProps("AWS_SECRET_ACCESS_KEY")} />
                  </div>
                </div>
              )}
              <p className="text-xs text-ink-500">
                Already have local files? Run <span className="font-mono">gp-notes sync --up</span> once to upload them.
                On a new machine, <span className="font-mono">gp-notes sync --down</span> brings everything down (the app
                also pulls files on demand).
              </p>
            </>
          )}
          <TestButton target="storage" beforeTest={saveIfDirty} label="Test storage (write, read, delete)" />
        </Section>

        {/* ── Pipeline ─────────────────────────────────────────────────── */}
        <Section
          id="pipeline"
          title="Pipeline defaults"
          description="Used for every run unless changed when you start it."
        >
          <Field label="Mode">
            <Segmented
              value={get("pipeline.mode") ?? "both"}
              onChange={v => set("pipeline.mode", v)}
              options={[
                { value: "both", label: "Both", hint: "Commentary + tables" },
                { value: "commentary", label: "Commentary", hint: "Narrative + sentiment" },
                { value: "tables", label: "Tables", hint: "Table data only" },
              ]}
            />
          </Field>
          <Field label="PDF parser">
            <Segmented
              value={parser}
              onChange={v => set("pipeline.parser", v)}
              options={[
                { value: "llamaparse", label: "LlamaParse", hint: "Hosted · best on dense tables" },
                { value: "docling", label: "Docling", hint: "Local · free · needs the docling extra" },
              ]}
            />
          </Field>
          <div className="grid gap-5 md:grid-cols-3">
            {parser === "llamaparse" && (
              <Field label="LlamaParse tier" help="Cost-effective is ~3x cheaper but can drop rows from dense tables.">
                <SelectInput
                  value={get("pipeline.llamaparse_tier") ?? "agentic"}
                  onChange={v => set("pipeline.llamaparse_tier", v)}
                  options={cfg.choices.tiers}
                />
              </Field>
            )}
            <Field label="Extraction model">
              <SelectInput
                value={get("pipeline.extraction_model") ?? ""}
                onChange={v => set("pipeline.extraction_model", v || null)}
                options={modelOptions(cfg.choices.default_extraction_model)}
              />
            </Field>
            <Field label="Matching model">
              <SelectInput
                value={get("pipeline.matching_model") ?? ""}
                onChange={v => set("pipeline.matching_model", v || null)}
                options={modelOptions(cfg.choices.default_matching_model)}
              />
            </Field>
          </div>
          <Collapsible title="Fund-name aliases (optional)">
            <p className="text-xs text-ink-500">
              Filename acronym → the start of the fund name in your holdings data. Only needed for acronyms that
              can't be derived from the names (e.g. a renamed fund).
            </p>
            <KeyValueEditor
              value={get("pipeline.asset_prefix_aliases")}
              onChange={v => set("pipeline.asset_prefix_aliases", v)}
              keyPlaceholder="ACDLF"
              valuePlaceholder="Ares Senior Direct Lending Fund"
            />
          </Collapsible>
        </Section>

        {/* ── Output ───────────────────────────────────────────────────── */}
        <Section id="output" title="Output" description="CSV files are always written to the output folder.">
          <Toggle
            checked={get("output.write_xlsx") ?? true}
            onChange={v => set("output.write_xlsx", v)}
            label="Also write Excel (.xlsx) files"
          />
          <Toggle
            checked={dbEnabled}
            onChange={v => set("output.database.enabled", v)}
            label="Write results to a database table"
            help="After each run and each combine. Can be the holdings database."
          />
          {dbEnabled && (
            <div className="space-y-5 rounded-lg bg-ink-50 p-4">
              <SecretInput {...secretProps("RESULTS_DB_URL")} />
              <div className="grid gap-4 md:grid-cols-3">
                <Field label="Table">
                  <TextInput mono value={get("output.database.table")} onChange={v => set("output.database.table", v)} />
                </Field>
                <Field label="Schema">
                  <TextInput
                    mono
                    value={get("output.database.schema")}
                    onChange={v => set("output.database.schema", v || null)}
                    placeholder="(default)"
                  />
                </Field>
                <Field label="If the table exists">
                  <SelectInput
                    value={get("output.database.if_exists") ?? "upsert"}
                    onChange={v => set("output.database.if_exists", v)}
                    options={[
                      { value: "upsert", label: "Update rows per PDF (recommended)" },
                      { value: "replace", label: "Replace whole table" },
                      { value: "append", label: "Append only" },
                    ]}
                  />
                </Field>
              </div>
              <TestButton target="results_db" beforeTest={saveIfDirty} />
            </div>
          )}
        </Section>

        {/* ── General ──────────────────────────────────────────────────── */}
        <Section id="general" title="General">
          <Field label="Client / book label" help="Written to SOURCE_TABLE when your holdings data has none.">
            <TextInput value={get("client.name")} onChange={v => set("client.name", v)} />
          </Field>
          <div className="grid gap-4 md:grid-cols-2">
            <Field label="Data folder" help="PDF cache and parsed markdown. Relative to the repo, or absolute.">
              <TextInput mono value={get("paths.data_dir")} onChange={v => set("paths.data_dir", v)} />
            </Field>
            <Field label="Output folder" help="Results, matching caches and run logs.">
              <TextInput mono value={get("paths.output_dir")} onChange={v => set("paths.output_dir", v)} />
            </Field>
          </div>
        </Section>

        <AdvancedYaml cfg={cfg} onSaved={() => setDraft(null)} hasUnsaved={settingsDirty} />
      </div>

      {/* Save bar */}
      <div
        className={cn(
          "fixed bottom-6 right-8 z-20 flex items-center gap-3 rounded-xl border border-ink-200 bg-white px-4 py-3 shadow-xl ring-1 ring-black/5 transition-all",
          dirty ? "translate-y-0 opacity-100" : "pointer-events-none translate-y-4 opacity-0",
        )}
      >
        <span className="h-2 w-2 rounded-full bg-amber-500" />
        <span className="text-sm text-ink-700">{cfg.exists ? "You have unsaved changes" : "Settings not saved yet"}</span>
        {cfg.exists && (
          <button className="btn btn-sm" onClick={discard} disabled={saving}>
            <RotateCcw className="h-3.5 w-3.5" /> Discard
          </button>
        )}
        <button className="btn btn-primary btn-sm" onClick={save} disabled={saving}>
          {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
          Save changes
        </button>
      </div>
    </div>
  );
}

function AdvancedYaml({ cfg, onSaved, hasUnsaved }: { cfg: ConfigResponse; onSaved: () => void; hasUnsaved: boolean }) {
  const queryClient = useQueryClient();
  const { data } = useQuery({ queryKey: ["config-raw", cfg.settings_path], queryFn: getRawSettings });
  const [text, setText] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // Load the file, and reload it whenever it changes on disk (e.g. after a form save).
  useEffect(() => {
    if (data) setText(data.text);
  }, [data?.text]);

  const save = async () => {
    if (text === null) return;
    setBusy(true);
    try {
      await saveRawSettings(text);
      await queryClient.invalidateQueries();
      onSaved();
      setText(null);
      toast.success("settings.yaml saved");
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Section
      id="advanced"
      title="Advanced: edit settings.yaml"
      description="The full file, for options the form doesn't cover. Secrets must stay as ${ENV_VAR} references."
    >
      {hasUnsaved && (
        <p className="rounded-lg bg-amber-50 p-3 text-xs text-amber-900">
          Save or discard the form changes above first; saving here replaces the whole file.
        </p>
      )}
      <TextArea value={text ?? ""} onChange={setText} rows={18} />
      <div className="flex gap-2">
        <button className="btn" onClick={save} disabled={busy || hasUnsaved || text === null || text === data?.text}>
          {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />} Save YAML
        </button>
        <button className="btn btn-ghost" onClick={() => setText(data?.text ?? "")} disabled={text === data?.text}>
          Revert
        </button>
      </div>
    </Section>
  );
}

function shortPath(p: string): string {
  const parts = p.split("/");
  return parts.length > 3 ? `…/${parts.slice(-2).join("/")}` : p;
}
