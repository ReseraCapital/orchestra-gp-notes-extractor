// Typed wrappers around the backend API (app/backend/api/*).
import axios from "axios";
import type {
  CachedPdf,
  ConfigResponse,
  ConnectionTest,
  SecretStatus,
  SetupStatus,
  TestTarget,
  HoldingsResponse,
  Job,
  MappingResponse,
  ResultGroup,
  RunLogEntry,
  RunOptionsResponse,
  RunRequest,
  SettingsSummary,
  SourceDocument,
  TableJson,
} from "../types";

const api = axios.create({ baseURL: "/api" });

/** Human-readable message from an axios error (FastAPI puts it in `detail`). */
export function errorMessage(e: unknown): string {
  const anyE = e as any;
  return anyE?.response?.data?.detail ?? anyE?.message ?? String(e);
}

// Settings
export const getSettings = () => api.get<SettingsSummary>("/settings").then(r => r.data);

// Configuration (Settings page)
export const getConfig = () => api.get<ConfigResponse>("/config").then(r => r.data);
export const getSetupStatus = () => api.get<SetupStatus>("/config/status").then(r => r.data);
export const saveSecrets = (values: Record<string, string | null>) =>
  api.put<{ secrets: SecretStatus[] }>("/config/secrets", { values }).then(r => r.data);
export const saveSettings = (settings: Record<string, any>) =>
  api.put<{ saved: string }>("/config/settings", { settings }).then(r => r.data);
export const getRawSettings = () =>
  api.get<{ text: string; exists: boolean }>("/config/settings/raw").then(r => r.data);
export const saveRawSettings = (text: string) =>
  api.put<{ saved: string }>("/config/settings/raw", { text }).then(r => r.data);
export const testConnection = (target: TestTarget) =>
  api.post<ConnectionTest>(`/config/test/${target}`).then(r => r.data);

// PDFs
export const listPdfs = () => api.get<CachedPdf[]>("/pdfs").then(r => r.data);
export const listSourceDocuments = (since?: string, until?: string) =>
  api.get<SourceDocument[]>("/pdfs/source", { params: { since, until } }).then(r => r.data);
export const fetchDocuments = (body: { since?: string; until?: string; doc_ids?: string[] | null; force?: boolean }) =>
  api.post<Job>("/pdfs/fetch", body).then(r => r.data);
export const pdfFileUrl = (filename: string) => `/api/pdfs/file/${encodeURIComponent(filename)}`;

// Runs / jobs
export const getRunOptions = () => api.get<RunOptionsResponse>("/runs/options").then(r => r.data);
export const startRun = (body: RunRequest) => api.post<Job>("/runs", body).then(r => r.data);
export const listJobs = () => api.get<Job[]>("/runs").then(r => r.data);
export const getJob = (id: string) => api.get<Job>(`/runs/${id}`).then(r => r.data);
export const cancelJob = (id: string) =>
  api.post<{ cancelled: boolean }>(`/runs/${id}/cancel`).then(r => r.data);

// Results
export const listResults = () => api.get<ResultGroup[]>("/results").then(r => r.data);
export const readResultFile = (name: string) =>
  api.get<TableJson>("/results/file", { params: { name } }).then(r => r.data);
export const readCombined = () => api.get<TableJson>("/results/combined").then(r => r.data);
export const downloadUrl = (name: string) => `/api/results/download?name=${encodeURIComponent(name)}`;

// Post-process
export const combineResults = (write_database: boolean) =>
  api.post<Job>("/postprocess/combine", { write_database }).then(r => r.data);

// Mappings
export const getNameMapping = () => api.get<MappingResponse>("/mappings/names").then(r => r.data);
export const getFundMapping = () => api.get<MappingResponse>("/mappings/funds").then(r => r.data);
export const getHoldings = (q?: string) =>
  api.get<HoldingsResponse>("/mappings/holdings", { params: { q: q || undefined } }).then(r => r.data);
export const reloadHoldings = () =>
  api.post<{ rows: number }>("/mappings/holdings/reload").then(r => r.data);

// Logs
export const listLogs = () => api.get<RunLogEntry[]>("/logs").then(r => r.data);
