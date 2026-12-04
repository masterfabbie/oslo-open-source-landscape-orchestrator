// Systems with their instances; a system opens to show its instances (closed at first, open
// while the instance type filter is active). Diagnostics agents come last, in their own group
// that is closed at first. Systems or instances can be selected.

import { Fragment, useEffect, useState } from "react";
import type { CustomInstanceRow, DatabaseRow, InstanceRow, SystemRow, TargetType } from "../lib/types";
import type { Selection } from "./selection";
import { StatusBadge, StatusDot, useApp } from "./ui";

interface Props {
  rows: { system: SystemRow; instances: InstanceRow[] }[];
  expandAll: boolean;
  selection: Selection;
  onSelect: (kind: TargetType, ids: number[], add: boolean) => void;
  onOpen: (id: number) => void;
  onOpenInstance: (id: number) => void;
  onOpenDatabase?: (id: number) => void;
  onOpenCustom?: (id: number) => void;
  openId: number | null;
  openInstanceId: number | null;
  openDatabaseId?: number | null;
  openCustomId?: number | null;
}

const OPEN_KEY = "lo.landscape.open";

function loadOpen(): Set<number> {
  try {
    return new Set(JSON.parse(sessionStorage.getItem(OPEN_KEY) ?? "[]") as number[]);
  } catch {
    return new Set();
  }
}

export function SystemsTable({
  rows,
  expandAll,
  selection,
  onSelect,
  onOpen,
  onOpenInstance,
  onOpenDatabase,
  openDatabaseId,
  onOpenCustom,
  openCustomId,
  openId,
  openInstanceId,
}: Props) {
  const { t } = useApp();
  const [open, setOpen] = useState<Set<number>>(loadOpen);
  // Systems whose group of diagnostics agents is open.
  const [openAgents, setOpenAgents] = useState<Set<number>>(new Set());
  // Instances whose group of databases (HANA tenants) is open.
  const [openDatabases, setOpenDatabases] = useState<Set<number>>(new Set());
  useEffect(() => {
    try {
      sessionStorage.setItem(OPEN_KEY, JSON.stringify([...open]));
    } catch {
      // storage not available: the tree only forgets what was open
    }
  }, [open]);

  const selected = new Set(selection.ids);
  const systemIds = rows.map((r) => r.system.id);
  const allSystems =
    selection.kind === "SYSTEM" && systemIds.length > 0 && systemIds.every((id) => selected.has(id));
  const toggle = (id: number) =>
    setOpen((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  if (!rows.length) return <p className="oslo-empty">{t("filter.no_match")}</p>;

  return (
    <div className="oslo-table-wrap">
      <div className="oslo-tree-tools">
        <button type="button" className="link" onClick={() => setOpen(new Set(systemIds))}>
          {t("tree.expand_all")}
        </button>
        <button type="button" className="link" onClick={() => setOpen(new Set())}>
          {t("tree.collapse_all")}
        </button>
      </div>
      <table className="oslo-table">
        <thead>
          <tr>
            <th className="oslo-check">
              <input
                type="checkbox"
                aria-label={t("ui.select_all_systems")}
                checked={allSystems}
                onChange={(e) => onSelect("SYSTEM", systemIds, e.target.checked)}
              />
            </th>
            <th>{t("field.system")}</th>
            <th>{t("field.status")}</th>
            <th>{t("field.instances")}</th>
            <th>{t("field.pool")}</th>
            <th>{t("deps.depends_on")}</th>
            <th>{t("field.tags")}</th>
            <th>{t("ui.activity")}</th>
          </tr>
        </thead>
        {rows.map(({ system, instances }) => {
          const isOpen = expandAll || open.has(system.id);
          const hosts = [...new Set(system.instances.map((i) => i.host.name))];
          return (
            <tbody key={system.id} className={openId === system.id ? "oslo-current" : undefined}>
              <tr className={`oslo-system${selection.kind === "SYSTEM" && selected.has(system.id) ? " oslo-selected" : ""}`}>
                <td className="oslo-check">
                  <input
                    type="checkbox"
                    aria-label={t("ui.select", { name: system.name })}
                    checked={selection.kind === "SYSTEM" && selected.has(system.id)}
                    onChange={(e) => onSelect("SYSTEM", [system.id], e.target.checked)}
                  />
                </td>
                <td>
                  <span className="oslo-name-cell">
                    <button
                      type="button"
                      className="oslo-toggle"
                      aria-expanded={isOpen}
                      aria-label={t("tree.toggle")}
                      disabled={expandAll}
                      onClick={() => toggle(system.id)}
                    >
                      <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
                        <path d={isOpen ? "M2 4l4 4 4-4" : "M4 2l4 4-4 4"} fill="none" stroke="currentColor" strokeWidth="1.6" />
                      </svg>
                    </button>
                    <button type="button" className="oslo-open" onClick={() => onOpen(system.id)}>
                      {system.name}
                    </button>
                  </span>
                  {system.description && <span className="oslo-sub">{system.description}</span>}
                </td>
                <td>
                  <StatusBadge status={system.status} />
                </td>
                <td>
                  <span className="oslo-squares" aria-label={t("ui.instance_count", { count: system.instances.length })}>
                    {system.instances.map((i) => (
                      <StatusDot key={i.id} status={i.status} />
                    ))}
                    {(system.databases ?? []).map((d) => (
                      <StatusDot key={`db${d.id}`} status={d.status} />
                    ))}
                    {(system.custom_instances ?? []).map((c) => (
                      <StatusDot key={`ci${c.id}`} status={c.status} />
                    ))}
                  </span>
                  <span className="oslo-sub">{hosts.join(", ")}</span>
                </td>
                <td>{system.pool?.name ?? ""}</td>
                <td className="oslo-mono">{system.depends_on.join(", ")}</td>
                <td>
                  <Tags tags={system.tags} />
                </td>
                <td>
                  {system.activity && (
                    <a className="oslo-badge oslo-badge-running" href={`/activities/${system.activity.id}`}>
                      {t(`kind.${system.activity.kind}`)} · {t(`activity.${system.activity.status}`)}
                    </a>
                  )}
                </td>
              </tr>
              {isOpen && (() => {
                const main = instances.filter((i) => !i.agent);
                const agents = instances.filter((i) => i.agent).sort((a, b) => a.label.localeCompare(b.label));
                const agentsOpen = expandAll || openAgents.has(system.id);
                const renderInstance = (instance: InstanceRow) => (
                  <Fragment key={instance.id}>
                    {renderInstanceRow(instance)}
                    {renderInstanceDatabases(instance)}
                  </Fragment>
                );
                // HANA: SYSTEMDB and tenants, folded below the instance like the agents.
                const renderInstanceDatabases = (instance: InstanceRow) => {
                  const own = instance.databases ?? [];
                  if (!own.length) return null;
                  const dbOpen = expandAll || openDatabases.has(instance.id);
                  return (
                    <>
                      <tr className="oslo-instance oslo-agent-group">
                        <td />
                        <td className="oslo-indent oslo-indent-2" colSpan={7}>
                          <button
                            type="button"
                            className="oslo-toggle"
                            aria-expanded={dbOpen}
                            disabled={expandAll}
                            onClick={() =>
                              setOpenDatabases((current) => {
                                const next = new Set(current);
                                if (next.has(instance.id)) next.delete(instance.id);
                                else next.add(instance.id);
                                return next;
                              })
                            }
                          >
                            <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
                              <path d={dbOpen ? "M2 4l4 4 4-4" : "M4 2l4 4-4 4"} fill="none" stroke="currentColor" strokeWidth="1.6" />
                            </svg>
                          </button>{" "}
                          <span className="oslo-muted">
                            {t("ui.databases")} ({own.length})
                          </span>{" "}
                          {own.map((d) => (
                            <StatusDot key={d.id} status={d.status} label={`${d.name}: ${t(`status.${d.status}`)}`} />
                          ))}
                        </td>
                      </tr>
                      {dbOpen && own.map((d) => renderDatabase(d, true))}
                    </>
                  );
                };
                const renderInstanceRow = (instance: InstanceRow) => {
                    const checked = selection.kind === "INSTANCE" && selected.has(instance.id);
                    return (
                      <tr
                        key={instance.id}
                        className={`oslo-instance${checked ? " oslo-selected" : ""}${instance.agent ? " oslo-agent" : ""}${openInstanceId === instance.id ? " oslo-current-row" : ""}`}
                      >
                        <td className="oslo-check">
                          <input
                            type="checkbox"
                            aria-label={t("ui.select", { name: instance.label })}
                            checked={checked}
                            onChange={(e) => onSelect("INSTANCE", [instance.id], e.target.checked)}
                          />
                        </td>
                        <td className="oslo-indent">
                          <button type="button" className="oslo-open oslo-mono" onClick={() => onOpenInstance(instance.id)}>
                            {instance.label}
                          </button>
                          <span className="oslo-sub">
                            {instance.type ? t(`itype.${instance.type}`) : t(`ui.role.${instance.role}`)}
                          </span>
                        </td>
                        <td>
                          <StatusBadge status={instance.status} />
                        </td>
                        <td>
                          <a href={`/hosts/${instance.host.id}`}>{instance.host.name}</a>
                          {instance.hostname !== instance.host.name && <span className="oslo-sub">{instance.hostname}</span>}
                        </td>
                        <td></td>
                        <td className="oslo-mono">{instance.depends_on.join(", ")}</td>
                        <td></td>
                        <td></td>
                      </tr>
                    );
                };
                // Databases are not selectable (no operations yet); hidden while the instance
                // type filter shows only some instances.
                const complete = instances.length === system.instances.length;
                const databases = complete ? (system.databases ?? []) : [];
                // Services and containers: operated from the detail panel, not selectable.
                const customs = complete ? (system.custom_instances ?? []) : [];
                const renderCustom = (custom: CustomInstanceRow) => (
                  <tr
                    key={`ci${custom.id}`}
                    className={`oslo-instance oslo-database${openCustomId === custom.id ? " oslo-current-row" : ""}`}
                  >
                    <td className="oslo-check" />
                    <td className="oslo-indent">
                      <button type="button" className="oslo-open" onClick={() => onOpenCustom?.(custom.id)}>
                        {custom.label}
                      </button>
                      <span className="oslo-sub">{t(`custom_instance.kind.${custom.kind}`)}</span>
                    </td>
                    <td>
                      <StatusBadge status={custom.status} />
                    </td>
                    <td>
                      <a href={`/hosts/${custom.host.id}`}>{custom.host.name}</a>
                      <span className="oslo-sub oslo-mono">{custom.target}</span>
                    </td>
                    <td></td>
                    <td></td>
                    <td></td>
                    <td></td>
                  </tr>
                );
                const renderDatabase = (database: DatabaseRow, nested = false) => (
                  <tr
                    key={`db${database.id}`}
                    className={`oslo-instance oslo-database${openDatabaseId === database.id ? " oslo-current-row" : ""}`}
                  >
                    <td className="oslo-check" />
                    <td className={nested ? "oslo-indent oslo-indent-2" : "oslo-indent"}>
                      <button type="button" className="oslo-open oslo-mono" onClick={() => onOpenDatabase?.(database.id)}>
                        {nested ? database.name : database.label}
                      </button>
                      <span className="oslo-sub">{t("ui.database")}</span>
                    </td>
                    <td>
                      <StatusBadge status={database.status} />
                    </td>
                    <td>
                      <a href={`/hosts/${database.host.id}`}>{database.host.name}</a>
                    </td>
                    <td></td>
                    <td></td>
                    <td></td>
                    <td></td>
                  </tr>
                );
                return (
                  <>
                    {main.map(renderInstance)}
                    {databases.map((d) => renderDatabase(d))}
                    {customs.map(renderCustom)}
                    {agents.length > 0 && (
                      <tr className="oslo-instance oslo-agent-group">
                        <td />
                        <td className="oslo-indent" colSpan={7}>
                          <button
                            type="button"
                            className="oslo-toggle"
                            aria-expanded={agentsOpen}
                            disabled={expandAll}
                            onClick={() =>
                              setOpenAgents((current) => {
                                const next = new Set(current);
                                if (next.has(system.id)) next.delete(system.id);
                                else next.add(system.id);
                                return next;
                              })
                            }
                          >
                            <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
                              <path d={agentsOpen ? "M2 4l4 4 4-4" : "M4 2l4 4-4 4"} fill="none" stroke="currentColor" strokeWidth="1.6" />
                            </svg>
                          </button>{" "}
                          <span className="oslo-muted">
                            {t("agents.group")} ({agents.length})
                          </span>
                        </td>
                      </tr>
                    )}
                    {agentsOpen && agents.map(renderInstance)}
                  </>
                );
              })()}
            </tbody>
          );
        })}
      </table>
    </div>
  );
}

export function Tags({ tags }: { tags: string[] }) {
  return (
    <span className="oslo-tags">
      {tags.map((tag) => (
        <span key={tag} className="oslo-tag">
          {tag}
        </span>
      ))}
    </span>
  );
}
