/** Types and pure helpers for the admin module pages (#22). The status is computed by the API; the web only shows it. */

export const MODULE_STATUSES = ["failing", "degraded", "unknown", "healthy"] as const;
export type ModuleStatus = (typeof MODULE_STATUSES)[number];

export const LOG_LEVELS = ["DEBUG", "INFO", "WARNING", "ERROR"] as const;
export type LogLevel = (typeof LOG_LEVELS)[number];

export type Tone = "safe" | "watch" | "critical" | "info";

export interface ModuleAdminRow {
  module: string;
  calls: number;
  errors: number;
  p95_ms: number | null;
  window: number;
  log_level: LogLevel;
  status: ModuleStatus;
}

export interface ContractCallView {
  module: string;
  operation: string;
  outcome: "ok" | "error" | "cancelled";
  error_type: string | null;
  duration_ms: number;
  ended_at: string;
  request_id: string | null;
  trace_id: string | null;
}

export interface ModuleAdminList {
  scope: "api_process";
  rows: ModuleAdminRow[];
}

export interface ModuleAdminDetail {
  row: ModuleAdminRow;
  recent: ContractCallView[];
}

export function statusTone(status: ModuleStatus): Tone {
  return status === "failing" ? "critical" : status === "degraded" ? "watch" : status === "healthy" ? "safe" : "info";
}

/** The p95 latency in ms, or an em dash when the module has no call in its window. */
export function formatP95(p95: number | null): string {
  return p95 === null ? "—" : `${Math.round(p95 * 10) / 10} ms`;
}

/** Failing first, then degraded, unknown, healthy; each group by module name (the order the API already sends). */
export function sortRows(rows: ModuleAdminRow[]): ModuleAdminRow[] {
  const rank = (s: ModuleStatus) => MODULE_STATUSES.indexOf(s);
  return [...rows].sort((a, b) => rank(a.status) - rank(b.status) || a.module.localeCompare(b.module));
}

export function parseLogLevel(raw: unknown): LogLevel | null {
  return typeof raw === "string" && (LOG_LEVELS as readonly string[]).includes(raw) ? (raw as LogLevel) : null;
}

/** A module name as the API accepts it; anything else is ignored rather than put into a URL. */
export function parseModuleName(raw: unknown): string | null {
  return typeof raw === "string" && /^[a-z][a-z0-9_]*$/.test(raw) ? raw : null;
}

export function failingCount(rows: ModuleAdminRow[]): number {
  return rows.filter((r) => r.status === "failing").length;
}
