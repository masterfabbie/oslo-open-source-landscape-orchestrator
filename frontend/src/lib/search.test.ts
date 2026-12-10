import { describe, expect, it } from "vitest";
import { hostCounts, matchesQuery, matchesWords, onHosts, selectShown } from "./search";

describe("search of lists", () => {
  const instance = ["E83/02 (hsysape83)", "E83", "Zentrale Dienste", "sapapp160", "hsysape83"];
  it("needs every word somewhere, ignoring case", () => {
    expect(matchesWords("", instance)).toBe(true);
    expect(matchesWords("app16", instance)).toBe(true);
    expect(matchesWords("APP16 e83", instance)).toBe(true);
    expect(matchesWords("app16 hana", instance)).toBe(false);
    expect(matchesWords("zentrale", [null, "Zentrale Dienste", undefined])).toBe(true);
  });
  it("takes groups separated by commas as alternatives", () => {
    expect(matchesQuery("", instance)).toBe(true);
    expect(matchesQuery(" , ", instance)).toBe(true);
    expect(matchesQuery("sapdb1, sapapp160", instance)).toBe(true);
    expect(matchesQuery("sapdb1, sapapp2", instance)).toBe(false);
    expect(matchesQuery("hana, app16 e83", instance)).toBe(true);
    expect(matchesQuery("hana, app16 dev", instance)).toBe(false);
  });
  it("filters by the chosen hosts", () => {
    expect(onHosts([], 3)).toBe(true);
    expect(onHosts([], undefined)).toBe(true);
    expect(onHosts([1, 3], 3)).toBe(true);
    expect(onHosts([1], 3)).toBe(false);
    expect(onHosts([1], undefined)).toBe(false);
  });
  it("counts the entries per host, sorted by name", () => {
    const names: Record<number, string> = { 1: "sapdb1", 2: "sapapp10", 3: "sapapp2" };
    expect(hostCounts([{ host_id: 1 }, { host_id: 2 }, { host_id: 1 }, { host_id: 3 }, {}], (id) => names[id])).toEqual([
      { id: 3, name: "sapapp2", count: 1 },
      { id: 2, name: "sapapp10", count: 1 },
      { id: 1, name: "sapdb1", count: 2 },
    ]);
  });
  it("adds the shown ones to the chosen ones", () => {
    expect(selectShown([1, 2], [2, 3])).toEqual([1, 2, 3]);
  });
});
