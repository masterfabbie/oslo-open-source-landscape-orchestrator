import { describe, expect, it } from "vitest";
import { matchesWords, selectShown } from "./search";

describe("search of lists", () => {
  const instance = ["E83/02 (hsysape83)", "E83", "Zentrale Dienste", "sapapp160", "hsysape83"];
  it("needs every word somewhere, ignoring case", () => {
    expect(matchesWords("", instance)).toBe(true);
    expect(matchesWords("app16", instance)).toBe(true);
    expect(matchesWords("APP16 e83", instance)).toBe(true);
    expect(matchesWords("app16 hana", instance)).toBe(false);
    expect(matchesWords("zentrale", [null, "Zentrale Dienste", undefined])).toBe(true);
  });
  it("adds the shown ones to the chosen ones", () => {
    expect(selectShown([1, 2], [2, 3])).toEqual([1, 2, 3]);
  });
});
