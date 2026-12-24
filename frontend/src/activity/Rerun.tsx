// "Run again" for a failed, partly failed or cancelled activity: a question that shows what
// would run and what is left out, and for templates the choice between continuing at the
// failed step and starting from the beginning. The server works out the plan (rerun.py).

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../lib/api";
import { activityNumber } from "../lib/numbers";
import type { Activity, RerunItem, RerunPlan } from "../lib/types";
import { useApp } from "../landscape/ui";

const AGAIN = new Set(["FAILED", "PARTIAL", "CANCELLED"]);
// Not worth a word: parts run with their activity, a second run is linked.
const SILENT = new Set(["part", "status", "again"]);

export function canRerun(activity: Activity): boolean {
  return activity.parent_id === null && AGAIN.has(activity.status);
}

export function useRerunPlan(activity: Activity | undefined) {
  return useQuery({
    queryKey: ["activity", activity?.id, "rerun", activity?.status],
    queryFn: () => api<RerunPlan>(`/activities/${activity?.id}/rerun`),
    enabled: !!activity && canRerun(activity),
  });
}

/** Links to the run before and the run after this one, and why it cannot run again. */
export function RerunLinks({ rerunOf, plan }: { rerunOf: number | null; plan: RerunPlan | undefined }) {
  const { t } = useApp();
  const by = plan?.rerun_by ?? null;
  const reason = plan?.reason && !SILENT.has(plan.reason) ? plan.reason : null;
  if (rerunOf === null && by === null && !reason) return null;
  return (
    <p className="oslo-activity-meta">
      {rerunOf !== null && (
        <span>
          {t("rerun.of")} <a href={`/activities/${rerunOf}`}>{activityNumber(rerunOf)}</a>
        </span>
      )}
      {by !== null && (
        <span>
          {t("rerun.by")} <a href={`/activities/${by}`}>{activityNumber(by)}</a>
        </span>
      )}
      {reason && <span>{t(`rerun.reason.${reason}`)}</span>}
    </p>
  );
}

function Items({ title, items }: { title: string; items: RerunItem[] }) {
  const { t } = useApp();
  if (!items.length) return null;
  return (
    <div>
      <h3>{title}</h3>
      <ul>
        {items.map((item) => (
          <li key={item.position ?? 0}>
            {item.position !== null && `${item.position}. `}
            {t(item.label)} <span className="oslo-mono oslo-muted">{item.targets.join(", ")}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function RerunPanel({ activityId, plan, onClose, onStarted }: { activityId: number; plan: RerunPlan; onClose: () => void; onStarted: (id: number) => void }) {
  const { t } = useApp();
  const [chosen, setChosen] = useState(plan.modes[0]?.mode);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const mode = plan.modes.find((m) => m.mode === chosen) ?? plan.modes[0];
  if (!mode) return null;
  const start = async () => {
    setBusy(true);
    setError(null);
    try {
      const started = await api<Activity>(`/activities/${activityId}/rerun`, { method: "POST", body: { mode: mode.mode } });
      onStarted(started.id);
    } catch (exc) {
      setError((exc as Error).message);
      setBusy(false);
    }
  };
  return (
    <section className="oslo-card oslo-rerun-panel" aria-label={t("rerun.button")}>
      <h2>{t("rerun.button")}</h2>
      {plan.modes.length > 1 &&
        plan.modes.map((m) => (
          <label key={m.mode} className="oslo-rerun-mode">
            <input type="radio" name="rerun-mode" checked={m.mode === mode.mode} onChange={() => setChosen(m.mode)} />
            {t(`rerun.mode.${m.mode}`)}
          </label>
        ))}
      {plan.restarted && <p>{t("rerun.restarted")}</p>}
      <Items title={t("rerun.skipped")} items={mode.skipped} />
      <Items title={t("rerun.runs")} items={mode.runs} />
      <p className="oslo-muted">{t("rerun.warning")}</p>
      {error && (
        <p className="flash error" role="alert">
          {error}
        </p>
      )}
      <div className="oslo-form-buttons">
        <button type="button" className="oslo-primary" disabled={busy} onClick={() => void start()}>
          {t("rerun.start")}
        </button>
        <button type="button" className="oslo-secondary" onClick={onClose}>
          {t("ui.close")}
        </button>
      </div>
    </section>
  );
}
