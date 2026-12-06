// Configuration → Systems → a system: its services and containers (custom instances). OSLO
// starts and stops them with oslo_unit of the OSLO operations; the host decides which ones in
// oslo/allowed_units. Added from that list (or typed in), changed and removed here.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../lib/api";
import { ActionForm, Messages, useAction } from "../lib/forms";
import type { CustomInstanceRow } from "../lib/types";
import { StatusBadge, useApp } from "../landscape/ui";
type HostInfo = { id: number; name: string };

export interface CustomInstanceInfo extends Omit<CustomInstanceRow, "host"> {
  host_id: number;
  host_name: string;
  system_name: string | null;
  last_status: string;
}

interface AllowedUnit {
  kind: "service" | "container";
  target: string;
  status: string;
  custom_instance_id: number | null;
}

const ROLES = ["database", "central", "application"] as const;

interface Values {
  name: string;
  host_id: number | "";
  kind: "service" | "container";
  target: string;
  role: (typeof ROLES)[number];
  start_priority: string;
  description: string;
}

function valuesOf(custom: CustomInstanceInfo): Values {
  return {
    name: custom.name,
    host_id: custom.host_id,
    kind: custom.kind,
    target: custom.target,
    role: custom.role,
    start_priority: custom.start_priority ?? "",
    description: custom.description ?? "",
  };
}

function body(values: Values, systemId: number | null) {
  return {
    ...values,
    name: values.name.trim(),
    target: values.target.trim(),
    start_priority: values.start_priority.trim() || null,
    description: values.description.trim() || null,
    system_id: systemId,
  };
}

/** A name from the unit: "scc_daemon.service" → "scc_daemon". */
export function suggestName(target: string): string {
  return target.replace(/\.service$/, "").slice(0, 64);
}

export function CustomInstancesSection({ systemId, hosts }: { systemId: number; hosts: HostInfo[] }) {
  const { t } = useApp();
  const queries = useQueryClient();
  const all = useQuery({ queryKey: ["custom-instances"], queryFn: () => api<CustomInstanceInfo[]>("/custom-instances") });
  const action = useAction();
  const [editing, setEditing] = useState<number | null>(null);
  const [adding, setAdding] = useState(false);
  const reload = () => queries.invalidateQueries({ queryKey: ["custom-instances"] });
  const own = (all.data ?? []).filter((c) => c.system_id === systemId);
  const free = (all.data ?? []).filter((c) => c.system_id === null);

  const save = async (custom: CustomInstanceInfo, values: Values, target: number | null) => {
    await api(`/custom-instances/${custom.id}`, { method: "PUT", body: body(values, target) });
    await reload();
  };

  return (
    <>
      <Messages error={action.error} />
      {own.length ? (
        <div className="oslo-table-wrap">
          <table className="oslo-table oslo-compact">
            <thead>
              <tr>
                <th>{t("field.name")}</th>
                <th>{t("custom_instance.unit")}</th>
                <th>{t("field.host")}</th>
                <th>{t("field.role")}</th>
                <th>{t("field.priority")}</th>
                <th>{t("field.status")}</th>
                <th>{t("field.actions")}</th>
              </tr>
            </thead>
            <tbody>
              {own.map((c) =>
                editing === c.id ? (
                  <tr key={c.id}>
                    <td colSpan={7}>
                      <CustomForm
                        hosts={hosts}
                        initial={valuesOf(c)}
                        submit={t("action.save")}
                        onCancel={() => setEditing(null)}
                        onSubmit={async (values) => {
                          await save(c, values, systemId);
                          setEditing(null);
                        }}
                      />
                    </td>
                  </tr>
                ) : (
                  <tr key={c.id}>
                    <td>
                      {c.name}
                      {c.description && <span className="oslo-sub">{c.description}</span>}
                    </td>
                    <td>
                      <span className="oslo-mono">{c.target}</span>
                      <span className="oslo-sub">{t(`custom_instance.kind.${c.kind}`)}</span>
                    </td>
                    <td>{c.host_name}</td>
                    <td>{t(`ui.role.${c.role}`)}</td>
                    <td className="oslo-mono">{c.start_priority ?? ""}</td>
                    <td>
                      <StatusBadge status={c.last_status} />
                    </td>
                    <td className="oslo-row-actions">
                      <button type="button" className="link" onClick={() => setEditing(c.id)}>
                        {t("custom_instance.edit")}
                      </button>{" "}
                      <button
                        type="button"
                        className="link"
                        disabled={action.busy}
                        onClick={() => void action.run(() => save(c, valuesOf(c), null))}
                      >
                        {t("custom_instance.remove")}
                      </button>{" "}
                      <button
                        type="button"
                        className="link"
                        disabled={action.busy}
                        onClick={() => {
                          if (window.confirm(t("custom_instance.delete_confirm", { name: c.name })))
                            void action.run(async () => {
                              await api(`/custom-instances/${c.id}`, { method: "DELETE" });
                              await reload();
                            });
                        }}
                      >
                        {t("custom_instance.delete")}
                      </button>
                    </td>
                  </tr>
                ),
              )}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="oslo-muted">{t("custom_instance.none")}</p>
      )}
      {free.length > 0 && (
        <>
          <h3>{t("custom_instance.unassigned")}</h3>
          <ul className="oslo-plain-list">
            {free.map((c) => (
              <li key={c.id}>
                {c.name} <span className="oslo-muted oslo-mono">{c.target}</span>{" "}
                <span className="oslo-muted">{c.host_name}</span>{" "}
                <button type="button" className="link" disabled={action.busy} onClick={() => void action.run(() => save(c, valuesOf(c), systemId))}>
                  {t("custom_instance.assign")}
                </button>{" "}
                <button
                  type="button"
                  className="link"
                  disabled={action.busy}
                  onClick={() => {
                    if (window.confirm(t("custom_instance.delete_confirm", { name: c.name })))
                      void action.run(async () => {
                        await api(`/custom-instances/${c.id}`, { method: "DELETE" });
                        await reload();
                      });
                  }}
                >
                  {t("custom_instance.delete")}
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
      {adding ? (
        <>
          <h3>{t("custom_instance.add")}</h3>
          <CustomForm
            hosts={hosts}
            initial={EMPTY_CUSTOM}
            submit={t("custom_instance.add")}
            pick
            onCancel={() => setAdding(false)}
            onSubmit={async (values) => {
              await api("/custom-instances", { method: "POST", body: body(values, systemId) });
              await reload();
              setAdding(false);
            }}
          />
        </>
      ) : (
        <p>
          <button type="button" className="oslo-secondary" onClick={() => setAdding(true)}>
            {t("custom_instance.add")}
          </button>
        </p>
      )}
    </>
  );
}

function CustomForm({
  hosts,
  initial,
  submit,
  pick,
  onSubmit,
  onCancel,
}: {
  hosts: HostInfo[];
  initial: Values;
  submit: string;
  pick?: boolean;
  onSubmit: (values: Values) => Promise<void>;
  onCancel: () => void;
}) {
  const { t } = useApp();
  const [values, setValues] = useState<Values>(initial);
  return (
    <ActionForm submit={submit} onSubmit={() => onSubmit(values)}>
      <CustomFields hosts={hosts} values={values} onChange={setValues} pick={pick} required />
      <p>
        <button type="button" className="link" onClick={onCancel}>
          {t("custom_instance.cancel")}
        </button>
      </p>
    </ActionForm>
  );
}

export const EMPTY_CUSTOM: Values = { name: "", host_id: "", kind: "service", target: "", role: "application", start_priority: "", description: "" };
export type CustomValues = Values;

/** The body of a new service or container for POST /systems (custom_instances). */
export function customBody(values: Values) {
  return body(values, null);
}

/** Whether host, unit or name of a service or container is missing. */
export function customMissing(values: Values): boolean {
  return values.host_id === "" || !values.target.trim() || !values.name.trim();
}

/** The fields of a service or container, without a form of their own (also used inside the
 * form of a new system). required marks host, unit and name as required for the browser. */
export function CustomFields({
  hosts,
  values,
  onChange,
  pick,
  required,
}: {
  hosts: HostInfo[];
  values: Values;
  onChange: (values: Values) => void;
  pick?: boolean;
  required?: boolean;
}) {
  const { t } = useApp();
  const set = (change: Partial<Values>) => onChange({ ...values, ...change });
  // What the host allows (oslo_unit list), read when a host is chosen.
  const allowed = useQuery({
    queryKey: ["allowed-units", values.host_id],
    queryFn: () => api<AllowedUnit[]>(`/hosts/${values.host_id}/allowed-units`),
    enabled: values.host_id !== "",
    retry: false,
  });
  const choices = (allowed.data ?? []).filter((u) => u.custom_instance_id === null);
  return (
    <>
      <div className="oslo-form-grid">
        <label className="oslo-field">
          {t("field.host")}
          <select value={values.host_id} required={required} onChange={(e) => set({ host_id: e.target.value ? Number(e.target.value) : "" })}>
            <option value="">–</option>
            {hosts.map((h) => (
              <option key={h.id} value={h.id}>
                {h.name}
              </option>
            ))}
          </select>
        </label>
        {pick && values.host_id !== "" && (
          <label className="oslo-field">
            {t("custom_instance.allowed")}
            <select
              value=""
              onChange={(e) => {
                const unit = choices.find((u) => `${u.kind} ${u.target}` === e.target.value);
                if (unit) set({ kind: unit.kind, target: unit.target, name: values.name || suggestName(unit.target) });
              }}
            >
              <option value="">
                {allowed.isPending ? t("ui.loading") : allowed.error ? t("custom_instance.allowed_error") : choices.length ? "–" : t("custom_instance.allowed_none")}
              </option>
              {choices.map((u) => (
                <option key={`${u.kind} ${u.target}`} value={`${u.kind} ${u.target}`}>
                  {t(`custom_instance.kind.${u.kind}`)}: {u.target} ({u.status})
                </option>
              ))}
            </select>
            {allowed.error && <span className="oslo-sub">{(allowed.error as Error).message}</span>}
          </label>
        )}
      </div>
      <div className="oslo-form-grid">
        <label className="oslo-field">
          {t("custom_instance.kind")}
          <select value={values.kind} onChange={(e) => set({ kind: e.target.value as Values["kind"] })}>
            <option value="service">{t("custom_instance.kind.service")}</option>
            <option value="container">{t("custom_instance.kind.container")}</option>
          </select>
        </label>
        <label className="oslo-field">
          {t("custom_instance.unit")}
          <input className="oslo-mono" value={values.target} required={required} maxLength={200} onChange={(e) => set({ target: e.target.value })} />
        </label>
        <label className="oslo-field">
          {t("field.name")}
          <input value={values.name} required={required} maxLength={64} onChange={(e) => set({ name: e.target.value })} />
        </label>
        <label className="oslo-field">
          {t("field.role")}
          <select value={values.role} onChange={(e) => set({ role: e.target.value as Values["role"] })}>
            {ROLES.map((role) => (
              <option key={role} value={role}>
                {t(`ui.role.${role}`)}
              </option>
            ))}
          </select>
          <span className="oslo-sub">{t("custom_instance.role_hint")}</span>
        </label>
        <label className="oslo-field">
          {t("field.priority")}
          <input value={values.start_priority} maxLength={9} onChange={(e) => set({ start_priority: e.target.value })} />
        </label>
      </div>
      <label className="oslo-field">
        {t("field.description")}
        <input value={values.description} maxLength={2000} onChange={(e) => set({ description: e.target.value })} />
      </label>
    </>
  );
}
