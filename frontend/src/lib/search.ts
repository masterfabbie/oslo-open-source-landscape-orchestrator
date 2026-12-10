// Search of the lists in the configuration (systems: unassigned instances and databases).

/** Every word of the query must be found in one of the fields, ignoring case. */
export function matchesWords(query: string, fields: (string | null | undefined)[]): boolean {
  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return true;
  const text = fields.filter(Boolean).join(" ").toLowerCase();
  return words.every((word) => text.includes(word));
}

/** Like matchesWords, but groups separated by commas are alternatives
 * ("server1, serverb" finds both), as in the searches of hosts and systems. */
export function matchesQuery(query: string, fields: (string | null | undefined)[]): boolean {
  const groups = query.split(",").map((g) => g.trim()).filter(Boolean);
  if (!groups.length) return true;
  return groups.some((group) => matchesWords(group, fields));
}

/** True when no host is chosen or the entry is on one of the chosen hosts. */
export function onHosts(hostIds: number[], hostId: number | null | undefined): boolean {
  return !hostIds.length || (hostId != null && hostIds.includes(hostId));
}

/** Hosts with the number of entries on them, by name; hosts without entries are left out. */
export function hostCounts(
  entries: { host_id?: number | null }[],
  hostName: (id: number) => string,
): { id: number; name: string; count: number }[] {
  const counts = new Map<number, number>();
  for (const e of entries) if (e.host_id != null) counts.set(e.host_id, (counts.get(e.host_id) ?? 0) + 1);
  return [...counts]
    .map(([id, count]) => ({ id, name: hostName(id), count }))
    .sort((a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: "base", numeric: true }));
}

/** The chosen ids with all shown ones added. */
export function selectShown(chosen: number[], shown: number[]): number[] {
  return [...new Set([...chosen, ...shown])];
}
