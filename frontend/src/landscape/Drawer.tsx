// Panel on the right. A system shows a short summary and its last activities; an instance
// shows details in tabs (general, processes from GetProcessList, its activities); a host its
// facts and instances.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useEffect, useState } from "react";
import { ApiError, api } from "../lib/api";
import { type BundleReady, primaryOperation } from "../lib/categories";
import { hasRole } from "../lib/i18n";
import type {
  Activity,
  CustomInstanceRow,
  DatabaseRow,
  HostRow,
  InstanceRow,
  OperationDef,
  ProcessList,
  SystemRow,
} from "../lib/types";
import { reachOf } from "./filter";
import { OperationMenus } from "./OperationMenus";
import type { Selection } from "./selection";
import { Tags } from "./SystemsTable";
import type { Toast } from "./Toasts";
import { BundleBadge, StatusBadge, StatusDot, formatTime, useApp } from "./ui";

type Run = (op: OperationDef, selection: Selection) => void;

export const RECENT_ACTIVITIES = 5;

function useEscape(onClose: () => void) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !document.querySelector("dialog[open]")) onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
}

function Header({ title, subtitle, onClose, children }: { title: string; subtitle?: string; onClose: () => void; children?: ReactNode }) {
  const { t } = useApp();
  return (
    <div className="oslo-drawer-head">
      <div>
        <h2>{title}</h2>
        {subtitle && <span className="oslo-sub">{subtitle}</span>}
      </div>
      {children}
      <button type="button" className="oslo-close" onClick={onClose} aria-label={t("ui.close")}>
        ×
      </button>
    </div>
  );
}

function Operations({
  operations,
  selection,
  onRun,
  instance,
  bundleReady,
  status,
}: {
  operations: OperationDef[];
  selection: Selection;
  onRun: Run;
  instance?: InstanceRow;
  bundleReady?: BundleReady;
  status?: string;
}) {
  const instances = new Map(instance ? [[instance.id, instance]] : []);
  return (
    <div className="oslo-drawer-ops">
      <OperationMenus
        kind={selection.kind}
        ids={selection.ids}
        operations={operations}
        instances={instances}
        bundleReady={bundleReady}
        direction="down"
        primary={primaryOperation(status)}
        onRun={(op) => onRun(op, selection)}
      />
    </div>
  );
}

/** The last activities of a system, instance or host, newest first, each linked. */
export function RecentActivities({ filter }: { filter: string }) {
  const { t, language } = useApp();
  const { data, isPending } = useQuery({
    queryKey: ["landscape", "activities", filter],
    queryFn: () => api<Activity[]>(`/activities?limit=${RECENT_ACTIVITIES}&${filter}`),
  });
  if (isPending) return <p className="oslo-muted">{t("ui.loading")}</p>;
  if (!data?.length) return <p className="oslo-muted">{t("ui.no_activities")}</p>;
  return (
    <ul className="oslo-recent">
      {data.map((activity) => (
        <li key={activity.id}>
          <a href={`/activities/${activity.id}`}>
            <span className={`oslo-badge oslo-badge-${activityTone(activity.status)}`}>{t(`activity.${activity.status}`)}</span>
            <span className="oslo-recent-what">
              {t(`kind.${activity.kind}`)} <span className="oslo-mono">{activity.target_label}</span>
            </span>
            <span className="oslo-muted">
              {formatTime(activity.requested_at, language)}
              {activity.requested_by ? ` · ${activity.requested_by}` : ""}
            </span>
          </a>
        </li>
      ))}
    </ul>
  );
}

export function activityTone(status: string): string {
  switch (status) {
    case "SUCCEEDED":
      return "green";
    case "FAILED":
      return "red";
    case "PARTIAL":
      return "yellow";
    case "RUNNING":
    case "PENDING":
      return "running";
    default:
      return "gray";
  }
}

function instanceKind(instance: InstanceRow, t: (key: string) => string): string {
  return instance.type ? t(`itype.${instance.type}`) : t(`ui.role.${instance.role}`);
}

// --- system ----------------------------------------------------------------------------

export function SystemDrawer({
  system,
  operations,
  onClose,
  onRun,
  bundleReady,
  notify,
  onOpenInstance,
  onOpenDatabase,
  onOpenCustom,
}: {
  system: SystemRow | undefined;
  operations: OperationDef[];
  onClose: () => void;
  onRun: Run;
  bundleReady?: BundleReady;
  notify: (toast: Omit<Toast, "id">) => void;
  onOpenInstance: (id: number) => void;
  onOpenDatabase?: (id: number) => void;
  onOpenCustom?: (id: number) => void;
}) {
  const { t, role } = useApp();
  const queries = useQueryClient();
  const [refreshing, setRefreshing] = useState(false);
  useEscape(onClose);
  if (!system) return null;

  // As the system status: diagnostics agents do not count.
  // Services and containers count as well.
  const customs = system.custom_instances ?? [];
  const counted = [...system.instances.filter((i) => !i.agent), ...customs];
  const running = counted.filter((i) => i.status === "GREEN").length;
  const hosts = [...new Set([...system.instances, ...(system.databases ?? []), ...customs].map((i) => i.host.name))];

  const refresh = async () => {
    setRefreshing(true);
    try {
      const result = await api<{ warnings: string[] }>(`/systems/${system.id}/refresh`, { method: "POST" });
      for (const warning of result.warnings) notify({ kind: "error", text: warning });
      await queries.invalidateQueries({ queryKey: ["landscape"] });
    } finally {
      setRefreshing(false);
    }
  };

  return (
    <aside className="oslo-drawer" aria-label={system.name}>
      <Header title={system.name} subtitle={system.description ?? t("field.system")} onClose={onClose}>
        <StatusBadge status={system.status} />
      </Header>
      <p className={`oslo-summary-line oslo-tone-${system.status.toLowerCase()}`}>
        {t(customs.length ? "ui.members_running" : "ui.instances_running", { running, total: counted.length })}
      </p>
      <dl className="oslo-facts">
        {system.pool && (
          <>
            <dt>{t("field.pool")}</dt>
            <dd>{system.pool.name}</dd>
          </>
        )}
        <dt>{t("deps.depends_on")}</dt>
        <dd>{system.depends_on.join(", ") || t("deps.none")}</dd>
        <dt>{t("overview.hosts")}</dt>
        <dd>{hosts.join(", ")}</dd>
        {system.tags.length > 0 && (
          <>
            <dt>{t("field.tags")}</dt>
            <dd>
              <Tags tags={system.tags} />
            </dd>
          </>
        )}
      </dl>
      <Operations operations={operations} selection={{ kind: "SYSTEM", ids: [system.id] }} onRun={onRun} bundleReady={bundleReady} status={system.status} />
      <div className="oslo-drawer-links">
        <button type="button" className="secondary" onClick={refresh} disabled={refreshing}>
          {t("ui.refresh_status")}
        </button>
        <a href={`/systems/${system.id}`}>{t("ui.open_page")}</a>
        {hasRole(role, "configurator") && <a href={`/configuration/systems/${system.id}`}>{t("action.configure")}</a>}
      </div>

      {system.instances.length > 0 && <h3>{t("ui.instances_in_order")}</h3>}
      <ul className="oslo-instance-list">
        {system.instances.map((instance) => (
          <li key={instance.id}>
            <button type="button" onClick={() => onOpenInstance(instance.id)} className={instance.agent ? "oslo-agent" : undefined}>
              <StatusDot status={instance.status} label={t(`status.${instance.status}`)} />
              <span className="oslo-mono">{instance.label}</span>
              <span className="oslo-muted">{instanceKind(instance, t)}</span>
              <span className="oslo-muted oslo-right">{instance.host.name}</span>
            </button>
          </li>
        ))}
      </ul>
      {(system.databases ?? []).length > 0 && (
        <>
          <h3>{t("ui.databases")}</h3>
          <ul className="oslo-instance-list">
            {(system.databases ?? []).map((database) => (
              <li key={database.id}>
                <button type="button" onClick={() => onOpenDatabase?.(database.id)}>
                  <StatusDot status={database.status} label={t(`status.${database.status}`)} />
                  <span className="oslo-mono">{database.label}</span>
                  <span className="oslo-muted">{t("ui.database")}</span>
                  <span className="oslo-muted oslo-right">{database.host.name}</span>
                </button>
              </li>
            ))}
          </ul>
        </>
      )}

      {(system.custom_instances ?? []).length > 0 && (
        <>
          <h3>{t("custom_instance.title")}</h3>
          <ul className="oslo-instance-list">
            {(system.custom_instances ?? []).map((custom) => (
              <li key={custom.id}>
                <button type="button" onClick={() => onOpenCustom?.(custom.id)}>
                  <StatusDot status={custom.status} label={t(`status.${custom.status}`)} />
                  <span>{custom.label}</span>
                  <span className="oslo-muted">{t(`custom_instance.kind.${custom.kind}`)}</span>
                  <span className="oslo-muted oslo-right">{custom.host.name}</span>
                </button>
              </li>
            ))}
          </ul>
        </>
      )}

      <h3>{t("ui.recent_activities")}</h3>
      <RecentActivities filter={`system_id=${system.id}`} />
    </aside>
  );
}

// --- instance --------------------------------------------------------------------------

type InstanceTab = "general" | "status" | "databases" | "log";

function Processes({ instance }: { instance: InstanceRow }) {
  const { t, language } = useApp();
  const { data, isPending, isError, dataUpdatedAt, refetch, isFetching } = useQuery({
    queryKey: ["processes", instance.id],
    queryFn: () => api<ProcessList>(`/instances/${instance.id}/processes`),
    refetchInterval: 15_000,
  });
  if (isPending) return <p className="oslo-muted">{t("ui.loading")}</p>;
  if (isError || !data) return <p className="error-text">{t("ui.load_failed")}</p>;
  return (
    <>
      <div className="oslo-drawer-links">
        <StatusBadge status={data.status} />
        <span className="oslo-muted">{t("ui.checked_at", { time: formatTime(new Date(dataUpdatedAt).toISOString(), language) })}</span>
        <button type="button" className="link" onClick={() => void refetch()} disabled={isFetching}>
          {t("ui.read_again")}
        </button>
      </div>
      {data.error ? (
        <p className="error-text">
          {t("ui.processes_unavailable")}: {data.error}
        </p>
      ) : !data.processes.length ? (
        <p className="oslo-muted">{t("ui.no_processes")}</p>
      ) : (
        <table className="oslo-processes">
          <thead>
            <tr>
              <th>{t("ui.process")}</th>
              <th>{t("field.status")}</th>
              <th>{t("ui.started_at")}</th>
              <th>PID</th>
            </tr>
          </thead>
          <tbody>
            {data.processes.map((p) => (
              <tr key={`${p.name}-${p.pid}`}>
                <td>
                  <span className="oslo-mono">{p.name}</span>
                  <span className="oslo-sub">{p.description}</span>
                </td>
                <td>
                  <span className="oslo-process-status">
                    <StatusDot status={p.status} />
                    {p.text}
                  </span>
                  {p.elapsed && <span className="oslo-sub">{p.elapsed}</span>}
                </td>
                <td className="oslo-muted">{p.started}</td>
                <td className="oslo-mono">{p.pid || ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}

export function InstanceDrawer({
  instance,
  system,
  operations,
  onClose,
  onRun,
  bundleReady,
  onOpenSystem,
  onOpenDatabase,
}: {
  instance: InstanceRow | undefined;
  system: SystemRow | undefined;
  operations: OperationDef[];
  onClose: () => void;
  onRun: Run;
  bundleReady?: BundleReady;
  onOpenSystem: (id: number) => void;
  onOpenDatabase?: (id: number) => void;
}) {
  const { t, language } = useApp();
  const [tab, setTab] = useState<InstanceTab>("general");
  useEscape(onClose);
  useEffect(() => setTab("general"), [instance?.id]);
  if (!instance) return null;

  const databases = instance.databases ?? [];
  const tabs: [InstanceTab, string][] = [
    ["general", t("tab.general")],
    ["status", t("ui.tab_status")],
    ...(databases.length ? [["databases", `${t("ui.databases")} (${databases.length})`] as [InstanceTab, string]] : []),
    ["log", t("ui.tab_log")],
  ];
  return (
    <aside className="oslo-drawer" aria-label={instance.label}>
      <Header title={instance.label} subtitle={`${instanceKind(instance, t)} · ${instance.host.name}`} onClose={onClose}>
        <StatusBadge status={instance.status} />
      </Header>
      <nav className="tabs oslo-drawer-tabs" aria-label={instance.label}>
        {tabs.map(([key, label]) => (
          <a
            key={key}
            href={`#${key}`}
            aria-current={tab === key ? "page" : undefined}
            onClick={(event) => {
              event.preventDefault();
              setTab(key);
            }}
          >
            {label}
          </a>
        ))}
      </nav>

      {tab === "general" && (
        <>
          <dl className="oslo-facts">
            <dt>{t("field.type")}</dt>
            <dd>{instanceKind(instance, t)}</dd>
            <dt>{t("field.system")}</dt>
            <dd>
              {system ? (
                <button type="button" className="link" onClick={() => onOpenSystem(system.id)}>
                  {system.name}
                </button>
              ) : (
                "–"
              )}
            </dd>
            <dt>{t("field.sid")}</dt>
            <dd className="oslo-mono">{instance.sid}</dd>
            <dt>{t("ui.instance_number")}</dt>
            <dd className="oslo-mono">{instance.number}</dd>
            <dt>{t("field.host")}</dt>
            <dd>
              <a href={`/hosts/${instance.host.id}`}>{instance.host.name}</a>
            </dd>
            <dt>{t("field.hostname")}</dt>
            <dd className="oslo-mono">{instance.hostname}</dd>
            {instance.version && (
              <>
                <dt>{t("ui.kernel")}</dt>
                <dd className="oslo-mono">{instance.version}</dd>
              </>
            )}
            <dt>{t("field.priority")}</dt>
            <dd>{instance.start_priority ?? "–"}</dd>
            <dt>{t("deps.depends_on")}</dt>
            <dd>{instance.depends_on.join(", ") || t("deps.none")}</dd>
            <dt>{t("field.checked")}</dt>
            <dd>{formatTime(instance.status_checked_at, language) || "–"}</dd>
          </dl>
          <Operations
            operations={operations}
            selection={{ kind: "INSTANCE", ids: [instance.id] }}
            onRun={onRun}
            instance={instance}
            status={instance.status}
            bundleReady={bundleReady}
          />
        </>
      )}
      {tab === "status" && <Processes instance={instance} />}
      {tab === "databases" && (
        <ul className="oslo-instance-list">
          {databases.map((database) => (
            <li key={database.id}>
              <button type="button" onClick={() => onOpenDatabase?.(database.id)}>
                <StatusDot status={database.status} label={t(`status.${database.status}`)} />
                <span className="oslo-mono">{database.name}</span>
                <span className="oslo-muted oslo-right">{database.db_status}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {tab === "log" && <RecentActivities filter={`instance_id=${instance.id}`} />}
    </aside>
  );
}

// --- host ------------------------------------------------------------------------------

export function HostDrawer({
  host,
  systems,
  operations,
  onClose,
  onRun,
  bundleReady,
}: {
  host: HostRow | undefined;
  systems: SystemRow[];
  operations: OperationDef[];
  onClose: () => void;
  onRun: Run;
  bundleReady?: BundleReady;
}) {
  const { t, role, language } = useApp();
  useEscape(onClose);
  if (!host) return null;
  const onHost = systems.flatMap((s) => s.instances.filter((i) => i.host.id === host.id).map((i) => ({ system: s, instance: i })));
  return (
    <aside className="oslo-drawer" aria-label={host.name}>
      <Header title={host.name} subtitle={t("field.host")} onClose={onClose}>
        <StatusBadge status={reachOf(host)} prefix="reach" />
      </Header>
      <dl className="oslo-facts">
        <dt>{t("field.address")}</dt>
        <dd className="oslo-mono">{host.address}</dd>
        <dt>{t("field.hostagent")}</dt>
        <dd>{host.hostagent_version ?? "–"}</dd>
        <dt>{t("bundle.on_host")}</dt>
        <dd>
          <BundleBadge host={host} />
        </dd>
        <dt>{t("field.os")}</dt>
        <dd>
          {host.os ?? "–"}
          {host.os_kernel && host.os_kernel !== host.os && <span className="oslo-sub oslo-mono">{host.os_kernel}</span>}
        </dd>
        <dt>{t("field.stage")}</dt>
        <dd>{host.stage ? t(`stage.${host.stage}`) : t("stage.none")}</dd>
        <dt>{t("field.pool")}</dt>
        <dd>{host.pool?.name ?? t("pool.none")}</dd>
        <dt>{t("field.last_discovery")}</dt>
        <dd>{formatTime(host.last_discovery_at, language) || t("hosts.never")}</dd>
        {host.last_error && (
          <>
            <dt>{t("field.last_error")}</dt>
            <dd className="error-text">{host.last_error}</dd>
          </>
        )}
      </dl>
      <Operations operations={operations} selection={{ kind: "HOST", ids: [host.id] }} onRun={onRun} bundleReady={bundleReady} />
      <div className="oslo-drawer-links">
        <a href={`/hosts/${host.id}`}>{t("ui.open_page")}</a>
        {hasRole(role, "configurator") && <a href={`/configuration/hosts/${host.id}`}>{t("action.configure")}</a>}
      </div>
      <h3>{t("field.instances")}</h3>
      {onHost.length ? (
        <ul className="oslo-instance-list">
          {onHost.map(({ system, instance }) => (
            <li key={instance.id}>
              <span className="oslo-instance-row">
                <StatusDot status={instance.status} label={t(`status.${instance.status}`)} />
                <span className="oslo-mono">{instance.label}</span>
                <span className="oslo-muted">{system.name}</span>
              </span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="oslo-muted">{t("ui.no_instances_on_host")}</p>
      )}
      <h3>{t("ui.recent_activities")}</h3>
      <RecentActivities filter={`host_id=${host.id}`} />
    </aside>
  );
}

// --- database ------------------------------------------------------------------------------

/** A database of a system that is no instance (e.g. MaxDB of a content server): status and
 * components from ListDatabases of the host agent. OSLO does not operate it (yet). */
export function DatabaseDrawer({
  database,
  system,
  onClose,
  onOpenSystem,
}: {
  database: DatabaseRow | undefined;
  system: SystemRow | undefined;
  onClose: () => void;
  onOpenSystem: (id: number) => void;
}) {
  const { t, language } = useApp();
  useEscape(onClose);
  if (!database) return null;
  return (
    <aside className="oslo-drawer" aria-label={database.label}>
      <Header title={database.label} subtitle={t("ui.database")} onClose={onClose}>
        <StatusBadge status={database.status} />
      </Header>
      <dl className="oslo-facts">
        <dt>{t("field.system")}</dt>
        <dd>
          {system ? (
            <button type="button" className="link" onClick={() => onOpenSystem(system.id)}>
              {system.name}
            </button>
          ) : (
            "–"
          )}
        </dd>
        <dt>{t("field.host")}</dt>
        <dd>{database.host.name}</dd>
        <dt>{t("field.type")}</dt>
        <dd className="oslo-mono">{[database.vendor, database.type].filter(Boolean).join(" ")}</dd>
        <dt>{t("field.release")}</dt>
        <dd>{database.release ?? "–"}</dd>
        <dt>{t("field.status")}</dt>
        <dd className="oslo-mono">{database.db_status}</dd>
        <dt>{t("field.checked_at")}</dt>
        <dd>{formatTime(database.status_checked_at, language) || "–"}</dd>
      </dl>
      <p className="oslo-muted">{t("db.no_operations")}</p>
      <h3>{t("db.components")}</h3>
      {database.components.length ? (
        <ul className="oslo-instance-list">
          {database.components.map((component) => (
            <li key={component.name}>
              <span className="oslo-instance-row">
                <StatusDot status={DB_COLORS[component.status] ?? "UNKNOWN"} label={component.status} />
                <span>{component.description || component.name}</span>
                <span className="oslo-muted oslo-right">{component.text}</span>
              </span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="oslo-muted">{t("db.no_components")}</p>
      )}
    </aside>
  );
}

// Status of the host agent as a status colour, like models.DATABASE_COLORS.
const DB_COLORS: Record<string, string> = {
  RUNNING: "GREEN",
  STOPPED: "GRAY",
  STARTING: "YELLOW",
  STOPPING: "YELLOW",
  WARNING: "YELLOW",
  INSERVICE: "YELLOW",
  ERROR: "RED",
};

// --- custom instance (service or container) ------------------------------------------------

const CUSTOM_OPERATIONS = ["start", "stop", "restart"] as const;

export function CustomInstanceDrawer({
  custom,
  system,
  onClose,
  onOpenSystem,
  notify,
}: {
  custom: CustomInstanceRow | undefined;
  system: SystemRow | undefined;
  onClose: () => void;
  onOpenSystem: (id: number) => void;
  notify: (toast: Omit<Toast, "id">) => void;
}) {
  const { t, language, role } = useApp();
  const queries = useQueryClient();
  // Stop and restart need a second click, as in the action bar.
  const [confirming, setConfirming] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEscape(onClose);
  if (!custom) return null;
  const run = async (operation: (typeof CUSTOM_OPERATIONS)[number]) => {
    if (operation !== "start" && confirming !== operation) {
      setConfirming(operation);
      return;
    }
    setConfirming(null);
    setBusy(true);
    const label = `${t(`op.${operation}`)} ${custom.label}`;
    try {
      const activity = await api<Activity>(`/custom-instances/${custom.id}/${operation}`, { method: "POST" });
      notify({ kind: "success", text: t("ui.started", { operation: label }), activityId: activity.id });
      void queries.invalidateQueries({ queryKey: ["landscape"] });
    } catch (exc) {
      const text = exc instanceof ApiError && exc.status === 409 ? t("ui.busy") : String((exc as Error).message);
      notify({ kind: "error", text: `${label}: ${text}` });
    } finally {
      setBusy(false);
    }
  };
  return (
    <aside className="oslo-drawer" aria-label={custom.label}>
      <Header title={custom.label} subtitle={t(`custom_instance.kind.${custom.kind}`)} onClose={onClose}>
        <StatusBadge status={custom.status} />
      </Header>
      {hasRole(role, "operator") && (
        <div className="oslo-drawer-ops">
          {CUSTOM_OPERATIONS.map((operation) => (
            <button
              key={operation}
              type="button"
              className={confirming === operation ? "oslo-danger" : operation === primaryOperation(custom.status) ? "" : "secondary"}
              disabled={busy}
              onClick={() => void run(operation)}
            >
              {confirming === operation ? t("ui.confirm_operation", { operation: t(`op.${operation}`) }) : t(`op.${operation}`)}
            </button>
          ))}
        </div>
      )}
      <dl className="oslo-facts">
        <dt>{t("field.system")}</dt>
        <dd>
          {system ? (
            <button type="button" className="link" onClick={() => onOpenSystem(system.id)}>
              {system.name}
            </button>
          ) : (
            "–"
          )}
        </dd>
        <dt>{t("field.host")}</dt>
        <dd>{custom.host.name}</dd>
        <dt>{t("custom_instance.unit")}</dt>
        <dd className="oslo-mono">{custom.target}</dd>
        <dt>{t("field.role")}</dt>
        <dd>{t(`ui.role.${custom.role}`)}</dd>
        <dt>{t("field.priority")}</dt>
        <dd>{custom.start_priority ?? "–"}</dd>
        <dt>{t("field.status")}</dt>
        <dd className="oslo-mono">{custom.unit_status ?? "–"}</dd>
        <dt>{t("field.checked_at")}</dt>
        <dd>{formatTime(custom.status_checked_at, language) || "–"}</dd>
        {custom.description && (
          <>
            <dt>{t("field.description")}</dt>
            <dd>{custom.description}</dd>
          </>
        )}
      </dl>
      <p className="oslo-muted">{t("custom_instance.drawer_hint")}</p>
      {hasRole(role, "configurator") && system && (
        <div className="oslo-drawer-links">
          <a href={`/configuration/systems/${system.id}`}>{t("action.configure")}</a>
        </div>
      )}
      <h3>{t("ui.recent_activities")}</h3>
      <RecentActivities filter={`system_id=${custom.system_id ?? 0}`} />
    </aside>
  );
}
