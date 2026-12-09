// Logic of the reports (Berichte) without React: columns, filters, sorting, counts per version
// and CSV. The server only delivers the lists (/api/reports).

export interface Ref {
  id: number;
  name: string;
}

export interface HostRow {
  id: number;
  name: string;
  pool: Ref | null;
  stage: string | null;
  os: string | null;
  kernel: string | null;
  cpu_count: number | null;
  memory_kb: number | null;
  hostagent: string | null;
  bundle_version: string | null;
  bundle_state: string;
  reachable: boolean | null;
  instance_count: number;
  checked_at: string | null;
}

export interface InstanceRow {
  id: number;
  label: string;
  sid: string;
  number: string;
  type: string | null;
  host: Ref;
  system: Ref | null;
  pool: Ref | null;
  stage: string | null;
  kernel: string | null;
  kernel_release: string | null;
  kernel_patch: string | null;
  changelist: string | null;
  version_info: string | null;
  status: string;
  checked_at: string | null;
}

export interface DatabaseRow {
  id: number;
  label: string;
  name: string;
  type: string | null;
  vendor: string | null;
  release: string | null;
  host: Ref;
  instance: string | null;
  system: Ref | null;
  pool: Ref | null;
  stage: string | null;
  status: string | null;
  checked_at: string | null;
}

export interface VersionCount {
  version: string;
  count: number;
}

export interface SystemRow {
  id: number;
  name: string;
  pool: Ref | null;
  stage: string | null;
  instance_count: number;
  host_ids: number[];
  kernels: VersionCount[];
  mixed: boolean;
  database_releases: VersionCount[];
}

export interface Report {
  hosts: HostRow[];
  instances: InstanceRow[];
  databases: DatabaseRow[];
  systems: SystemRow[];
}

export type ReportKind = keyof Report;
export type Row = { id: number; pool: Ref | null; stage: string | null };

export interface Column<R> {
  key: string;
  /** Text key of the heading. */
  label: string;
  /** The value as text, for display, search, sorting, grouping and CSV. */
  text: (row: R) => string;
  /** Sort numbers as numbers (e.g. counts). */
  numeric?: boolean;
  /** Offered for "group by". */
  group?: boolean;
}

export interface Filters {
  text: string;
  pool: string; // "" all, "-" without pool, else the pool's name
  stage: string; // "" all, "-" without stage, else the stage
  /** Exact value of one column, e.g. chosen from the counts per version. */
  column: { key: string; value: string } | null;
}

export const NO_FILTERS: Filters = { text: "", pool: "", stage: "", column: null };

const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" });

/** Versions sort like numbers ("7.53 PL900" before "7.53 PL1100"); empty values last. */
export function compareText(a: string, b: string): number {
  if (!a || !b) return a ? -1 : b ? 1 : 0;
  return collator.compare(a, b);
}

export function filterRows<R extends Row>(rows: R[], columns: Column<R>[], filters: Filters): R[] {
  const words = filters.text.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const column = filters.column ? columns.find((c) => c.key === filters.column?.key) : undefined;
  return rows.filter((row) => {
    if (filters.pool && (filters.pool === "-" ? row.pool !== null : row.pool?.name !== filters.pool)) return false;
    if (filters.stage && (filters.stage === "-" ? row.stage !== null : row.stage !== filters.stage)) return false;
    if (column && column.text(row) !== filters.column?.value) return false;
    if (words.length) {
      const haystack = columns.map((c) => c.text(row)).join(" ").toLowerCase();
      if (!words.every((w) => haystack.includes(w))) return false;
    }
    return true;
  });
}

export function sortRows<R>(rows: R[], column: Column<R> | undefined, descending: boolean): R[] {
  if (!column) return rows;
  const sign = descending ? -1 : 1;
  return [...rows].sort((a, b) => {
    const x = column.text(a);
    const y = column.text(b);
    if (column.numeric && x && y) return sign * (Number(x) - Number(y));
    // Empty values stay last in both directions.
    if (!x || !y) return compareText(x, y);
    return sign * compareText(x, y);
  });
}

/** How many rows have each value of the column, sorted by value. */
export function countBy<R>(rows: R[], column: Column<R>): VersionCount[] {
  const counts = new Map<string, number>();
  for (const row of rows) {
    const value = column.text(row);
    counts.set(value, (counts.get(value) ?? 0) + 1);
  }
  return [...counts].map(([version, count]) => ({ version, count })).sort((a, b) => compareText(a.version, b.version));
}

/** The oldest time among the rows: the shown versions are at least that fresh. */
export function oldest(times: (string | null)[]): string | null {
  const known = times.filter((t): t is string => !!t).sort((a, b) => Date.parse(a) - Date.parse(b));
  return known[0] ?? null;
}

function csvField(value: string): string {
  // A leading =, +, - or @ would make a spreadsheet read a formula.
  const safe = /^[=+\-@]/.test(value) ? `'${value}` : value;
  return /[;"\r\n]/.test(safe) ? `"${safe.replaceAll('"', '""')}"` : safe;
}

/** CSV with semicolons (opens directly in a German Excel) and a BOM for the umlauts. */
export function toCsv<R>(rows: R[], columns: Column<R>[], heading: (column: Column<R>) => string): string {
  const lines = [columns.map((c) => csvField(heading(c))), ...rows.map((row) => columns.map((c) => csvField(c.text(row))))];
  return "﻿" + lines.map((fields) => fields.join(";")).join("\r\n") + "\r\n";
}

/** Ids of the hosts behind the rows, for reading the versions again. */
export function hostIds(kind: ReportKind, rows: Row[]): number[] {
  const ids = rows.flatMap((row) => {
    if (kind === "hosts") return [row.id];
    if (kind === "systems") return (row as SystemRow).host_ids;
    return [(row as InstanceRow | DatabaseRow).host.id];
  });
  return [...new Set(ids)].sort((a, b) => a - b);
}

/** "7.53 PL1100" if all are the same, else "7.53 PL1100 (2), 7.53 PL1200 (1)". */
export function versionList(counts: VersionCount[]): string {
  return counts.map((c) => (counts.length > 1 ? `${c.version} (${c.count})` : c.version)).join(", ");
}
