// Filters of Configuration → Hosts, and the change of stage and pool for several hosts.
// Without React, with tests (hostFilter.test.ts).

import type { HostInfo } from "./types";

export interface HostFilters {
  /** Words in name, address, tags; all must match. */
  text: string;
  /** "" all, "-" without stage, else the stage. */
  stage: string;
  /** "" all, "-" without pool, else the pool's id. */
  pool: string;
  /** "" all, "never" not discovered yet, "unreachable" last discovery failed. */
  discovery: "" | "never" | "unreachable";
}

export const NO_HOST_FILTERS: HostFilters = { text: "", stage: "", pool: "", discovery: "" };

export function filterHosts(hosts: HostInfo[], f: HostFilters): HostInfo[] {
  const words = f.text.trim().toLowerCase().split(/[\s,]+/).filter(Boolean);
  return hosts.filter((h) => {
    if (f.stage && (f.stage === "-" ? h.stage !== null : h.stage !== f.stage)) return false;
    if (f.pool && (f.pool === "-" ? h.pool_id !== null : String(h.pool_id) !== f.pool)) return false;
    if (f.discovery === "never" && h.last_discovery_at) return false;
    if (f.discovery === "unreachable" && h.reachable !== false) return false;
    if (words.length) {
      const text = `${h.name} ${h.address} ${h.tags.join(" ")}`.toLowerCase();
      // Several names (e.g. pasted from the comma list when creating) find each of them.
      if (!words.some((w) => text.includes(w))) return false;
    }
    return true;
  });
}

/** "keep" leaves the value; "" clears it. */
export const KEEP = "keep";

/** Body of POST /hosts/settings or /systems/settings with only the fields to change, or null
 * if nothing changes. */
export function settingsBody(ids: number[], stage: string, pool: string, key: "host_ids" | "system_ids" = "host_ids"): Record<string, unknown> | null {
  const body: Record<string, unknown> = { [key]: ids };
  if (stage !== KEEP) body.stage = stage || null;
  if (pool !== KEEP) body.pool_id = pool ? Number(pool) : null;
  return Object.keys(body).length > 1 ? body : null;
}
