// Reports (Berichte): hosts, instances, databases and systems with their versions, for
// planning patches. Filters, sorting, counts per version and CSV run in the browser
// (report.ts); "read versions again" starts a discovery of the hosts behind the shown rows.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useMemo, useState } from "react";
import { STAGES } from "../configuration/types";
import { ApiError, api } from "../lib/api";
import { PageHead } from "../lib/forms";
import { hasRole } from "../lib/i18n";
import { StatusDot, formatTime, useApp, useLiveUpdates } from "../landscape/ui";
import {
  type Column,
  type DatabaseRow,
  type Filters,
  type HostRow,
  type InstanceRow,
  NO_FILTERS,
  type Report,
  type ReportKind,
  type Row,
  type SystemRow,
  countBy,
  filterRows,
  hostIds,
  oldest,
  sortRows,
  toCsv,
  versionList,
} from "./report";

type T = (key: string, values?: Record<string, unknown>) => string;

const TITLES: Record<ReportKind, string> = {
  hosts: "tab.hosts",
  instances: "rep.instances",
  databases: "rep.databases",
  systems: "tab.systems",
};

/** Columns of each report; ``cell`` renders a column differently from its text. */
interface Spec<R> {
  columns: Column<R>[];
  cell?: Record<string, (row: R) => ReactNode>;
  link: (row: R) => string;
  checked: (row: R) => string | null;
}

const pool = (r: Row) => r.pool?.name ?? "";

function specs(t: T): { [K in ReportKind]: Spec<Report[K][number]> } {
  const stage = (r: Row) => (r.stage ? t(`stage.${r.stage}`) : "");
  return {
    hosts: {
      columns: [
        { key: "name", label: "rep.host", text: (r) => r.name },
        { key: "pool", label: "filter.pool", text: pool, group: true },
        { key: "stage", label: "filter.stage", text: stage, group: true },
        { key: "os", label: "filter.os", text: (r) => r.os ?? "", group: true },
        { key: "kernel", label: "rep.os_kernel", text: (r) => r.kernel ?? "", group: true },
        { key: "hostagent", label: "filter.agent", text: (r) => r.hostagent ?? "", group: true },
        { key: "bundle", label: "rep.bundle", text: (r) => r.bundle_version ?? "", group: true },
        { key: "bundle_state", label: "rep.bundle_state", text: (r) => t(`bundle.state.${r.bundle_state}`), group: true },
        { key: "reachable", label: "filter.reach", text: (r) => (r.reachable === null ? "" : t(r.reachable ? "rep.yes" : "rep.no")), group: true },
        { key: "instances", label: "rep.instance_count", text: (r) => String(r.instance_count), numeric: true },
        { key: "checked", label: "rep.checked", text: (r) => r.checked_at ?? "" },
      ],
      link: (r) => `/landscape?tab=hosts&host=${r.id}`,
      checked: (r) => r.checked_at,
    } satisfies Spec<HostRow>,
    instances: {
      columns: [
        { key: "label", label: "rep.instance", text: (r) => r.label },
        { key: "type", label: "filter.type", text: (r) => (r.type ? t(`itype.${r.type}`) : ""), group: true },
        { key: "host", label: "rep.host", text: (r) => r.host.name },
        { key: "system", label: "rep.system", text: (r) => r.system?.name ?? "" },
        { key: "pool", label: "filter.pool", text: pool, group: true },
        { key: "stage", label: "filter.stage", text: stage, group: true },
        { key: "release", label: "rep.kernel_release", text: (r) => r.kernel_release ?? "", group: true },
        // Without a recognised form, the text of the host agent as it came.
        { key: "kernel", label: "rep.kernel", text: (r) => r.kernel ?? r.version_info ?? "", group: true },
        { key: "changelist", label: "rep.changelist", text: (r) => r.changelist ?? "" },
        { key: "status", label: "filter.status", text: (r) => t(`status.${r.status}`), group: true },
        { key: "checked", label: "rep.checked", text: (r) => r.checked_at ?? "" },
      ],
      cell: {
        status: (r) => (
          <>
            <StatusDot status={r.status} /> {t(`status.${r.status}`)}
          </>
        ),
      },
      link: (r) => `/landscape?instance=${r.id}`,
      checked: (r) => r.checked_at,
    } satisfies Spec<InstanceRow>,
    databases: {
      columns: [
        { key: "label", label: "rep.database", text: (r) => r.label },
        { key: "vendor", label: "rep.vendor", text: (r) => r.vendor ?? r.type ?? "", group: true },
        { key: "release", label: "rep.release", text: (r) => r.release ?? "", group: true },
        { key: "host", label: "rep.host", text: (r) => r.host.name },
        { key: "instance", label: "rep.instance", text: (r) => r.instance ?? "" },
        { key: "system", label: "rep.system", text: (r) => r.system?.name ?? "" },
        { key: "pool", label: "filter.pool", text: pool, group: true },
        { key: "stage", label: "filter.stage", text: stage, group: true },
        { key: "status", label: "filter.status", text: (r) => r.status ?? "", group: true },
        { key: "checked", label: "rep.checked", text: (r) => r.checked_at ?? "" },
      ],
      link: (r) => `/landscape?tab=hosts&host=${r.host.id}`,
      checked: (r) => r.checked_at,
    } satisfies Spec<DatabaseRow>,
    systems: {
      columns: [
        { key: "name", label: "rep.system", text: (r) => r.name },
        { key: "pool", label: "filter.pool", text: pool, group: true },
        { key: "stage", label: "filter.stage", text: stage, group: true },
        { key: "instances", label: "rep.instance_count", text: (r) => String(r.instance_count), numeric: true },
        { key: "kernels", label: "rep.kernel", text: (r) => versionList(r.kernels), group: true },
        { key: "mixed", label: "rep.mixed", text: (r) => (r.mixed ? t("rep.yes") : ""), group: true },
        { key: "db", label: "rep.db_release", text: (r) => versionList(r.database_releases), group: true },
      ],
      cell: {
        mixed: (r) => (r.mixed ? <span className="oslo-badge oslo-badge-yellow">{t("rep.yes")}</span> : null),
      },
      link: (r) => `/landscape?system=${r.id}`,
      checked: () => null,
    } satisfies Spec<SystemRow>,
  } as never;
}

export function ReportPage({ kind }: { kind: ReportKind }) {
  const { t, language, role } = useApp();
  useLiveUpdates(["reports"]);
  const report = useQuery({ queryKey: ["reports"], queryFn: () => api<Report>("/reports") });
  const spec = specs(t as T)[kind] as Spec<Row>;
  const all = (report.data?.[kind] ?? []) as Row[];

  const [filters, setFilters] = useState<Filters>(NO_FILTERS);
  const [sort, setSort] = useState<{ key: string; descending: boolean } | null>(null);
  const [group, setGroup] = useState("");
  const set = (change: Partial<Filters>) => setFilters((f) => ({ ...f, ...change }));

  const shown = useMemo(() => {
    const rows = filterRows(all, spec.columns, filters);
    return sortRows(rows, spec.columns.find((c) => c.key === sort?.key), sort?.descending ?? false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [report.data, kind, filters, sort, language]);
  const grouping = spec.columns.find((c) => c.key === group);
  const pools = [...new Set(all.map(pool).filter(Boolean))].sort();
  const asOf = oldest(shown.map(spec.checked));
  const filtered = filters !== NO_FILTERS && JSON.stringify(filters) !== JSON.stringify(NO_FILTERS);

  const heading = (c: Column<Row>) => t(c.label);
  const display = (c: Column<Row>, row: Row) => (c.key === "checked" ? formatTime(c.text(row) || null, language) : c.text(row));

  const download = () => {
    // Times in CSV as the server sends them (ISO with zone), readable by any program.
    const csv = toCsv(shown, spec.columns, heading);
    const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = `oslo-${kind}-${new Date().toISOString().slice(0, 10)}.csv`;
    link.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="oslo-page">
      <PageHead
        title={t(TITLES[kind])}
        extra={
          <>
            <button type="button" className="oslo-secondary" disabled={!shown.length} onClick={download}>
              {t("rep.csv")}
            </button>
            {hasRole(role, "configurator") && <RereadButton ids={hostIds(kind, shown)} />}
          </>
        }
        tabs={[{ href: `/reports/${kind}`, label: t("tab.overview"), current: true }]}
      />
      <p className="oslo-muted">{kind === "systems" ? t("rep.systems_hint") : asOf ? t("rep.as_of", { time: formatTime(asOf, language) }) : t("rep.as_of_none")}</p>
      <div className="oslo-form-buttons">
        <input className="oslo-filter-input" type="search" value={filters.text} placeholder={t("ui.search")} aria-label={t("ui.search")} onChange={(e) => set({ text: e.target.value })} />
        <label className="oslo-inline">
          {t("filter.pool")}
          <select value={filters.pool} onChange={(e) => set({ pool: e.target.value })}>
            <option value="">{t("pool.all")}</option>
            {pools.map((p) => (
              <option key={p} value={p}>
                {p}
              </option>
            ))}
            <option value="-">{t("rep.no_pool")}</option>
          </select>
        </label>
        <label className="oslo-inline">
          {t("filter.stage")}
          <select value={filters.stage} onChange={(e) => set({ stage: e.target.value })}>
            <option value="">{t("pool.all")}</option>
            {STAGES.map((s) => (
              <option key={s} value={s}>
                {t(`stage.${s}`)}
              </option>
            ))}
            <option value="-">{t("stage.none")}</option>
          </select>
        </label>
        <label className="oslo-inline">
          {t("rep.group_by")}
          <select value={group} onChange={(e) => setGroup(e.target.value)}>
            <option value="">{t("rep.group_none")}</option>
            {spec.columns
              .filter((c) => c.group)
              .map((c) => (
                <option key={c.key} value={c.key}>
                  {t(c.label)}
                </option>
              ))}
          </select>
        </label>
        {filters.column && (
          <button type="button" className="oslo-secondary" onClick={() => set({ column: null })} title={t("rep.remove_filter")}>
            {t(spec.columns.find((c) => c.key === filters.column?.key)?.label ?? "")} = {filters.column.value || t("rep.empty")} ✕
          </button>
        )}
        {filtered && (
          <button type="button" className="oslo-secondary" onClick={() => setFilters(NO_FILTERS)}>
            {t("filter.reset")}
          </button>
        )}
      </div>

      {grouping && shown.length > 0 && (
        <div className="oslo-table-wrap oslo-report-groups-wrap">
          <table className="oslo-table">
            <caption className="oslo-table-caption">{t("rep.counts", { column: t(grouping.label) })}</caption>
            <thead>
              <tr>
                <th>{t(grouping.label)}</th>
                <th className="oslo-num">{t("rep.count")}</th>
              </tr>
            </thead>
            <tbody>
              {countBy(shown, grouping).map((c) => (
                <tr key={c.version}>
                  <td>
                    <button type="button" className="link" onClick={() => set({ column: { key: grouping.key, value: c.version } })}>
                      {c.version || t("rep.empty")}
                    </button>
                  </td>
                  <td className="oslo-num">{c.count}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {report.isPending ? (
        <p className="oslo-muted">{t("ui.loading")}</p>
      ) : report.isError ? (
        <p className="oslo-level-error">{report.error.message}</p>
      ) : !shown.length ? (
        <p className="oslo-empty">{all.length ? t("filter.no_match") : t("rep.empty_list")}</p>
      ) : (
        <div className="oslo-table-wrap">
          <table className="oslo-table oslo-report">
            <caption className="oslo-table-caption">{t("rep.rows", { count: shown.length, total: all.length })}</caption>
            <thead>
              <tr>
                {spec.columns.map((c) => {
                  const current = sort?.key === c.key;
                  return (
                    <th key={c.key} aria-sort={current ? (sort.descending ? "descending" : "ascending") : undefined} className={c.numeric ? "oslo-num" : undefined}>
                      <button type="button" className="oslo-sort" onClick={() => setSort({ key: c.key, descending: current ? !sort.descending : false })}>
                        {t(c.label)}
                        <span aria-hidden="true">{current ? (sort.descending ? " ▼" : " ▲") : ""}</span>
                      </button>
                    </th>
                  );
                })}
              </tr>
            </thead>
            <tbody>
              {shown.map((row) => (
                <tr key={row.id}>
                  {spec.columns.map((c, index) => (
                    <td key={c.key} className={c.numeric ? "oslo-num" : undefined}>
                      {index === 0 ? <a href={spec.link(row)}>{c.text(row)}</a> : (spec.cell?.[c.key]?.(row) ?? display(c, row))}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

/** Starts a discovery of the hosts as one mass operation and links to it. */
function RereadButton({ ids }: { ids: number[] }) {
  const { t } = useApp();
  const queries = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ id?: number; error?: string } | null>(null);
  const run = async () => {
    setBusy(true);
    setResult(null);
    try {
      const activity = await api<{ id: number }>("/mass-operations", {
        method: "POST",
        body: { operation: "discover", target_type: "HOST", target_ids: ids, parallel: 5, stop_on_error: false },
      });
      setResult({ id: activity.id });
      await queries.invalidateQueries({ queryKey: ["reports"] });
    } catch (error) {
      setResult({ error: error instanceof ApiError || error instanceof Error ? error.message : String(error) });
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <button type="button" className="oslo-secondary" disabled={busy || !ids.length} title={t("rep.reread_hint", { count: ids.length })} onClick={run}>
        {t("rep.reread", { count: ids.length })}
      </button>
      {result?.id && (
        <a href={`/activities/${result.id}`} className="oslo-muted">
          {t("rep.reread_started")}
        </a>
      )}
      {result?.error && <span className="oslo-level-error">{result.error}</span>}
    </>
  );
}
