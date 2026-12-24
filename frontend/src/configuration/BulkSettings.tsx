// The bar above a list with chosen rows: "set stage and pool" for all of them (Configuration →
// Hosts and Systems). Further actions of the page come as children.

import { type ReactNode, useState } from "react";
import { useApp } from "../landscape/ui";
import { KEEP, settingsBody } from "./hostFilter";
import { type PoolInfo, STAGES } from "./types";

export function BulkSettings({
  ids,
  idsKey,
  pools,
  onApply,
  children,
}: {
  ids: number[];
  idsKey: "host_ids" | "system_ids";
  pools: PoolInfo[];
  /** Sends the body; true when saved, which resets the choice. */
  onApply: (body: Record<string, unknown>) => Promise<boolean>;
  children?: ReactNode;
}) {
  const { t } = useApp();
  const [stage, setStage] = useState(KEEP);
  const [pool, setPool] = useState(KEEP);
  const [busy, setBusy] = useState(false);
  const body = settingsBody(ids, stage, pool, idsKey);
  const apply = async () => {
    if (!body) return;
    setBusy(true);
    try {
      if (await onApply(body)) {
        setStage(KEEP);
        setPool(KEEP);
      }
    } finally {
      setBusy(false);
    }
  };
  if (!ids.length) return null;
  return (
    <div className="oslo-form-buttons oslo-bulk-bar" role="region" aria-label={t("hosts.selected", { count: ids.length })}>
      <strong>{t("hosts.selected", { count: ids.length })}</strong>
      <label className="oslo-inline">
        {t("field.stage")}
        <select value={stage} onChange={(e) => setStage(e.target.value)}>
          <option value={KEEP}>{t("hosts.keep")}</option>
          {STAGES.map((s) => (
            <option key={s} value={s}>
              {t(`stage.${s}`)}
            </option>
          ))}
          <option value="">{t("stage.none")}</option>
        </select>
      </label>
      <label className="oslo-inline">
        {t("field.pool")}
        <select value={pool} onChange={(e) => setPool(e.target.value)}>
          <option value={KEEP}>{t("hosts.keep")}</option>
          {pools.map((p) => (
            <option key={p.id} value={String(p.id)}>
              {p.name}
            </option>
          ))}
          <option value="">{t("pool.none")}</option>
        </select>
      </label>
      <button type="button" className="oslo-primary" disabled={!body || busy} onClick={() => void apply()}>
        {t("hosts.apply_settings")}
      </button>
      {children}
    </div>
  );
}
