export type RunMode = "commentary" | "tables" | "both";
export type PdfParser = "llamaparse" | "docling";
export type LlamaParseTier = "agentic" | "cost_effective";
export type JobStatus = "queued" | "running" | "done" | "error" | "cancelled" | "interrupted";
export type JobKind = "run" | "fetch" | "combine";

export interface SettingsSummary {
  configured: boolean;
  client: string;
  source: string;
  holdings: string;
  data_dir: string;
  output_dir: string;
  mode: RunMode;
  parser: string;
  extraction_model: string;
  matching_model: string;
  write_xlsx: boolean;
  storage: "local" | "azure" | "s3";
  database_output: { enabled: boolean; table: string; schema: string | null };
}

export interface RunOptionsResponse {
  modes: RunMode[];
  parsers: PdfParser[];
  tiers: LlamaParseTier[];
  models: string[];
  defaults: {
    mode: RunMode;
    parser: PdfParser;
    tier: LlamaParseTier;
    extraction_model: string;
    matching_model: string;
    write_database: boolean;
  };
}

export interface RunRequest {
  filenames?: string[];
  all?: boolean;
  mode?: RunMode;
  parser?: PdfParser;
  tier?: LlamaParseTier;
  extraction_model?: string;
  matching_model?: string;
  write_database?: boolean;
}

export interface CachedPdf {
  filename: string;
  doc_id: string;
  source: string;
  fund_name: string | null;
  report_date: string | null;
  size_bytes: number | null;
  stored: "local" | "cloud" | "both";
  has_results: boolean;
  latest_result: string | null;
}

export interface SourceDocument {
  doc_id: string;
  filename: string;
  title: string | null;
  fund_name: string | null;
  manager: string | null;
  report_date: string | null;
  source: string;
  cached: boolean;
}

export interface Job {
  id: string;
  kind: JobKind;
  label: string;
  status: JobStatus;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  status_file: string;
  log_file: string;
  error: string | null;
  result: Record<string, any> | null;
  filenames?: string[];
  mode?: RunMode | null;
}

export type StageKey =
  | "fetch"
  | "parse"
  | "extract_commentary"
  | "extract_tables"
  | "match_commentary"
  | "match_tables"
  | "consolidate"
  | "fundamentals"
  | "sentiment"
  | "write";

export type StageStatus = "pending" | "running" | "done" | "error" | "skipped";

export interface StageProgress {
  current: number;
  total: number;
  label?: string;
}

export interface Stage {
  key: StageKey;
  label: string;
  status: StageStatus;
  started_at?: string | null;
  finished_at?: string | null;
  elapsed_ms?: number | null;
  progress?: StageProgress | null;
  parallel_group?: string | null;
  note?: string | null;
}

export interface PipelineStatus {
  status: string;
  mode?: RunMode | null;
  pdf_filename: string;
  stages?: Stage[];
  result_counts?: { commentary: number; table: number };
  recent_results?: Record<string, any>[];
  errors: string[];
  started_at: string | null;
  updated_at: string | null;
  batch_mode?: boolean;
  current_pdf_index?: number;
  total_pdfs?: number;
  completed_pdfs?: any[];
  skipped_pdfs?: any[];
  failed_pdfs?: any[];
  batch_total_rows?: number;
  models?: { extraction?: string | null; matching?: string | null; parser?: string | null } | null;
}

export interface TableJson {
  path: string | null;
  columns: string[];
  rows: Record<string, any>[];
  row_count: number;
}

export interface ResultGroup {
  pdf: string;
  safe_name: string;
  latest_ts: string;
  run_count: number;
  files: { raw?: string; consolidated?: string; xlsx?: string; run?: string };
  mode: RunMode | null;
  rows: number | null;
}

export interface MappingResponse {
  total: number;
  entries: { key: string; value: any }[];
}

export interface HoldingsResponse {
  columns: string[];
  rows: Record<string, any>[];
  row_count: number;
  total: number;
}

export interface RunLogEntry {
  timestamp: string;
  pdf_filename: string;
  doc_id?: string;
  source?: string;
  batch_id: string | null;
  mode: RunMode;
  models: { extraction?: string; matching?: string; parser?: string; tier?: string };
  scope?: { how: string; manager: string | null; funds: number };
  report_date: string | null;
  raw_count: number;
  consolidated_count: number;
  match_summary: Record<string, number>;
  sentiment_summary: Record<string, number> | null;
  step_times?: Record<string, number>;
  duration_seconds: number;
  outputs?: Record<string, string>;
  errors: string[];
  [key: string]: any;
}

// ── Configuration (Settings page) ───────────────────────────────────────────
export interface SecretStatus {
  key: string;
  label: string;
  group: "api" | "factset" | "holdings" | "output" | "storage";
  help: string;
  is_set: boolean;
  preview: string | null;
}

export interface ConfigResponse {
  settings_path: string;
  env_path: string;
  exists: boolean;
  settings: Record<string, any>;
  secrets: SecretStatus[];
  choices: {
    models: string[];
    default_extraction_model: string;
    default_matching_model: string;
    tiers: string[];
  };
}

export interface SetupStatus {
  ready: boolean;
  steps: { key: string; label: string; done: boolean }[];
}

export interface ConnectionTest {
  ok: boolean;
  message: string;
  seconds: number;
}

export type TestTarget = "anthropic" | "source" | "holdings" | "results_db" | "storage";
