import { describe, expect, it } from "vitest";
import { suggestName } from "./CustomInstances";

describe("suggestName", () => {
  it("drops .service and keeps containers as they are", () => {
    expect(suggestName("scc_daemon.service")).toBe("scc_daemon");
    expect(suggestName("demo-web")).toBe("demo-web");
    expect(suggestName("a".repeat(80))).toHaveLength(64);
  });
});
