// Security keys (second factor) and recovery codes in "My account", and the page on which a
// user must set up the first key when it is mandatory.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { formatTime, useApp } from "../landscape/ui";
import { api } from "../lib/api";
import { ActionForm, PageHead, Section, go } from "../lib/forms";
import { type Confirmation, type KeyChallenge, confirmWithKey, createKey } from "../lib/webauthn";

export interface SecurityKey {
  id: number;
  name: string;
  rp_id: string;
  created_at: string;
  last_used_at: string | null;
}

export interface SecondFactor {
  keys: SecurityKey[];
  recovery_codes_left: number;
  required: boolean;
  host: string;
  problem: string | null;
}

const CODE_TOTAL = 10;

export function useSecondFactor() {
  return useQuery({ queryKey: ["second-factor"], queryFn: () => api<SecondFactor>("/me/second-factor") });
}

/** The key of the user, or a recovery code if ``code`` is not null; nothing without a key. */
export async function secondStep(hasKeys: boolean, code: string | null): Promise<Confirmation> {
  if (!hasKeys) return {};
  return code === null ? confirmWithKey() : { recovery_code: code };
}

/** Switch and field to confirm with a recovery code instead of a key. */
export function CodeInstead({ code, onChange }: { code: string | null; onChange: (code: string | null) => void }) {
  const { t } = useApp();
  return (
    <>
      <label className="oslo-inline">
        <input type="checkbox" checked={code !== null} onChange={(e) => onChange(e.target.checked ? "" : null)} /> {t("sf.use_code")}
      </label>
      {code !== null && (
        <label className="oslo-field">
          {t("sf.code")}
          <input value={code} required maxLength={64} autoComplete="off" spellCheck={false} onChange={(e) => onChange(e.target.value)} />
        </label>
      )}
    </>
  );
}

/** Asks for the password (and key or code), then runs ``onConfirm`` with it. */
function ConfirmForm({
  factor,
  submit,
  hint,
  withName = false,
  danger = false,
  onConfirm,
  onCancel,
}: {
  factor: SecondFactor;
  submit: string;
  hint: string;
  withName?: boolean;
  danger?: boolean;
  onConfirm: (confirmation: Confirmation, name: string) => Promise<unknown>;
  onCancel?: () => void;
}) {
  const { t } = useApp();
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState<string | null>(null);
  const hasKeys = factor.keys.length > 0;
  return (
    <ActionForm
      submit={submit}
      danger={danger}
      onSubmit={async () => onConfirm({ ...(await secondStep(hasKeys, code)), password }, name)}
    >
      <div className="oslo-form-grid">
        {withName && (
          <label className="oslo-field">
            {t("field.name")}
            <input value={name} required maxLength={64} placeholder={t("sf.name_hint")} onChange={(e) => setName(e.target.value)} />
          </label>
        )}
        <label className="oslo-field">
          {t("sf.password")}
          <input type="password" value={password} required autoComplete="current-password" onChange={(e) => setPassword(e.target.value)} />
        </label>
      </div>
      {hasKeys && <CodeInstead code={code} onChange={setCode} />}
      <p className="oslo-muted">{hint}</p>
      {onCancel && (
        <button type="button" className="oslo-secondary" onClick={onCancel}>
          {t("sf.cancel")}
        </button>
      )}
    </ActionForm>
  );
}

export function AddKeyForm({ factor, onAdded, onCancel }: { factor: SecondFactor; onAdded: (codes: string[] | null) => void; onCancel?: () => void }) {
  const { t } = useApp();
  return (
    <ConfirmForm
      factor={factor}
      submit={t("sf.add")}
      hint={t(factor.keys.length > 0 ? "sf.touch_hint_two" : "sf.touch_hint")}
      withName
      onCancel={onCancel}
      onConfirm={async (confirmation, name) => {
        const challenge = await api<KeyChallenge>("/me/security-keys/options", { method: "POST", body: confirmation });
        const credential = await createKey(challenge);
        const added = await api<{ recovery_codes: string[] | null }>("/me/security-keys", {
          method: "POST",
          body: { challenge_id: challenge.id, name, credential },
        });
        onAdded(added.recovery_codes);
      }}
    />
  );
}

/** New recovery codes, shown once; ``onDone`` after the user has saved them. */
export function RecoveryCodes({ codes, onDone }: { codes: string[]; onDone: () => void }) {
  const { t } = useApp();
  const [copied, setCopied] = useState(false);
  return (
    <div className="flash notice" role="status">
      <strong>{t("sf.codes_created")}</strong>
      <ul className="oslo-codes oslo-mono">
        {codes.map((code) => (
          <li key={code}>{code}</li>
        ))}
      </ul>
      <div className="oslo-form-buttons">
        <button
          type="button"
          className="oslo-secondary"
          onClick={async () => {
            await navigator.clipboard?.writeText(codes.join("\n"));
            setCopied(true);
          }}
        >
          {copied ? t("sf.codes_copied") : t("sf.codes_copy")}
        </button>
        <button type="button" className="oslo-primary" onClick={onDone}>
          {t("sf.codes_saved")}
        </button>
      </div>
    </div>
  );
}

export function SecurityKeysSection() {
  const { t, language } = useApp();
  const queries = useQueryClient();
  const { data } = useSecondFactor();
  // Open form: "add", "codes" or the key to remove.
  const [open, setOpen] = useState<"add" | "codes" | SecurityKey | null>(null);
  const [codes, setCodes] = useState<string[] | null>(null);
  if (!data) return null;
  const done = (created: string[] | null = null) => {
    setOpen(null);
    setCodes(created);
    void queries.invalidateQueries({ queryKey: ["second-factor"] });
  };
  const cancel = () => setOpen(null);
  return (
    <Section title={t("sf.title")} hint={t("sf.hint")}>
      {data.keys.length === 0 ? (
        <p className="oslo-muted">{t("sf.none")}</p>
      ) : (
        <div className="oslo-table-wrap">
          <table className="oslo-table oslo-compact">
            <thead>
              <tr>
                <th>{t("field.name")}</th>
                <th>{t("token.created_at")}</th>
                <th>{t("token.last_used")}</th>
                <th>{t("field.actions")}</th>
              </tr>
            </thead>
            <tbody>
              {data.keys.map((key) => (
                <tr key={key.id}>
                  <td>
                    {key.name}
                    {key.rp_id !== data.host && <span className="oslo-sub">{t("sf.key_host", { host: key.rp_id })}</span>}
                  </td>
                  <td className="oslo-muted">{formatTime(key.created_at, language)}</td>
                  <td className="oslo-muted">{key.last_used_at ? formatTime(key.last_used_at, language) : t("hosts.never")}</td>
                  <td>
                    <button type="button" className="oslo-danger-outline" onClick={() => setOpen(key)}>
                      {t("sf.remove")}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {data.keys.length > 0 && (
        <p>
          {t("sf.codes")}: {t("sf.codes_left", { count: data.recovery_codes_left, total: CODE_TOTAL })}
        </p>
      )}
      {codes && <RecoveryCodes codes={codes} onDone={() => setCodes(null)} />}
      {data.problem && <p className="flash warning">{t(`error.key_site_${data.problem}`)}</p>}
      {open === null && !codes && (
        <div className="oslo-form-buttons">
          {!data.problem && (
            <button type="button" className="oslo-primary" onClick={() => setOpen("add")}>
              {t("sf.add")}
            </button>
          )}
          {data.keys.length > 0 && (
            <button type="button" className="oslo-secondary" onClick={() => setOpen("codes")}>
              {t("sf.codes_new")}
            </button>
          )}
        </div>
      )}
      {open === "add" && (
        <>
          <p className="oslo-muted">{t("sf.host_hint", { host: data.host })}</p>
          <AddKeyForm factor={data} onAdded={done} onCancel={cancel} />
        </>
      )}
      {open === "codes" && (
        <ConfirmForm
          factor={data}
          submit={t("sf.codes_new")}
          hint={t("sf.codes_new_hint")}
          onCancel={cancel}
          onConfirm={async (confirmation) => {
            const created = await api<{ recovery_codes: string[] }>("/me/recovery-codes", { method: "POST", body: confirmation });
            done(created.recovery_codes);
          }}
        />
      )}
      {open !== null && typeof open === "object" && (
        <>
          <h3>{t("sf.remove_title", { name: open.name })}</h3>
          <ConfirmForm
            key={open.id}
            factor={data}
            submit={t("sf.remove")}
            hint={t("sf.remove_hint")}
            danger
            onCancel={cancel}
            onConfirm={async (confirmation) => {
              await api(`/me/security-keys/${open.id}/remove`, { method: "POST", body: confirmation });
              done();
            }}
          />
        </>
      )}
    </Section>
  );
}

/** Mandatory second factor, no key yet: nothing else is possible before this page is done. */
export function SecondFactorSetupPage() {
  const { t } = useApp();
  const { data } = useSecondFactor();
  const [codes, setCodes] = useState<string[] | null>(null);
  if (!data) return <p className="oslo-muted">{t("ui.loading")}</p>;
  return (
    <div className="oslo-page">
      <PageHead title={t("sf.setup_title")} />
      <Section hint={codes ? undefined : t("sf.setup_hint")}>
        {codes ? (
          <RecoveryCodes codes={codes} onDone={() => go("/")} />
        ) : data.problem ? (
          <p className="flash error">{t(`error.key_site_${data.problem}`)}</p>
        ) : (
          <>
            <p className="oslo-muted">{t("sf.host_hint", { host: data.host })}</p>
            <AddKeyForm factor={data} onAdded={(created) => (created ? setCodes(created) : go("/"))} />
          </>
        )}
      </Section>
    </div>
  );
}
