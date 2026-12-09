// Filters of Configuration → Systems. Without React, with tests (systemFilter.test.ts).

import type { SystemInfo } from "./types";

export interface SystemFilters {
  /** Words in name, description, tags, instances (SID/NR) and their hosts; one must match. */
  text: string;
  /** "" all, "-" without stage, else the stage. */
  stage: string;
  /** "" all, "-" without pool, else the pool's id. */
  pool: string;
}

export const NO_SYSTEM_FILTERS: SystemFilters = { text: "", stage: "", pool: "" };

export function filterSystems(systems: SystemInfo[], f: SystemFilters, hostName: (id: number) => string = () => ""): SystemInfo[] {
  const words = f.text.trim().toLowerCase().split(/[\s,]+/).filter(Boolean);
  return systems.filter((s) => {
    if (f.stage && (f.stage === "-" ? s.stage !== null : s.stage !== f.stage)) return false;
    if (f.pool && (f.pool === "-" ? s.pool_id !== null : String(s.pool_id) !== f.pool)) return false;
    if (words.length) {
      const text = [s.name, s.description ?? "", ...s.tags, ...s.instances.flatMap((i) => [i.label, hostName(i.host_id)])].join(" ").toLowerCase();
      // Several names (e.g. a list of SIDs) find each of them.
      if (!words.some((w) => text.includes(w))) return false;
    }
    return true;
  });
}
