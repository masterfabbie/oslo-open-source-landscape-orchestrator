import { describe, expect, it } from "vitest";
import { KEEP, NO_HOST_FILTERS, filterHosts, settingsBody } from "./hostFilter";
import type { HostInfo } from "./types";

const host = (id: number, name: string, extra: Partial<HostInfo> = {}) =>
  ({ id, name, address: name, tags: [], stage: null, pool_id: null, last_discovery_at: null, reachable: null, ...extra }) as HostInfo;

const hosts = [
  host(1, "sapapp1", { stage: "development", pool_id: 3, last_discovery_at: "2026-12-09T10:00:00+00:00", reachable: true }),
  host(2, "sapqas1", { tags: ["qas"] }),
  host(3, "sapqas2", { last_discovery_at: "2026-12-09T10:00:00+00:00", reachable: false }),
];
const ids = (f: Partial<typeof NO_HOST_FILTERS>) => filterHosts(hosts, { ...NO_HOST_FILTERS, ...f }).map((h) => h.id);

describe("host filters", () => {
  it("searches several names at once", () => {
    expect(ids({ text: "sapqas" })).toEqual([2, 3]);
    expect(ids({ text: "sapapp1, sapqas2" })).toEqual([1, 3]);
    expect(ids({ text: "QAS" })).toEqual([2, 3]);
  });

  it("filters by stage, pool and discovery", () => {
    expect(ids({ stage: "-" })).toEqual([2, 3]);
    expect(ids({ stage: "development" })).toEqual([1]);
    expect(ids({ pool: "-" })).toEqual([2, 3]);
    expect(ids({ pool: "3" })).toEqual([1]);
    expect(ids({ discovery: "never" })).toEqual([2]);
    expect(ids({ discovery: "unreachable" })).toEqual([3]);
  });

  it("sends only what changes", () => {
    expect(settingsBody([1, 2], KEEP, KEEP)).toBeNull();
    expect(settingsBody([1], "quality", KEEP)).toEqual({ host_ids: [1], stage: "quality" });
    expect(settingsBody([1], "", "4")).toEqual({ host_ids: [1], stage: null, pool_id: 4 });
    expect(settingsBody([1], KEEP, "")).toEqual({ host_ids: [1], pool_id: null });
    expect(settingsBody([1], "quality", KEEP, "system_ids")).toEqual({ system_ids: [1], stage: "quality" });
  });
});
