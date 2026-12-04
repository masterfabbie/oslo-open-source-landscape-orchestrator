// Search of the lists in the configuration (systems: unassigned instances and databases):
// every word of the query must be found in one of the fields, ignoring case.

export function matchesWords(query: string, fields: (string | null | undefined)[]): boolean {
  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return true;
  const text = fields.filter(Boolean).join(" ").toLowerCase();
  return words.every((word) => text.includes(word));
}

/** The chosen ids with all shown ones added. */
export function selectShown(chosen: number[], shown: number[]): number[] {
  return [...new Set([...chosen, ...shown])];
}
