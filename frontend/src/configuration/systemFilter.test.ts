import { describe, expect, it } from "vitest";
import { NO_SYSTEM_FILTERS, filterSystems } from "./systemFilter";
import type { InstanceInfo, SystemInfo } from "./types";

const system = (id: number, name: string, extra: Partial<SystemInfo> = {}) =>
  ({ id, name, description: null, tags: [], pool_id: null, stage: null, depends_on_ids: [], required_by_ids: [], instances: [], ...extra }) as SystemInfo;
const instance = (label: string, host_id: number) => ({ label, host_id }) as InstanceInfo;

const systems = [
  system(1, "DEV", { stage: "development", pool_id: 2, instances: [instance("DEV/00", 1)] }),
  system(2, "HDV", { description: "HANA of DEV", instances: [instance("HDV/02", 2)] }),
  system(3, "QAS", { stage: "quality", tags: ["sla=1"] }),
];
const hosts: Record<number, string> = { 1: "sapapp1", 2: "sapdb1" };
const ids = (f: Partial<typeof NO_SYSTEM_FILTERS>) => filterSystems(systems, { ...NO_SYSTEM_FILTERS, ...f }, (id) => hosts[id] ?? "").map((s) => s.id);

describe("system filters", () => {
  it("searches names, descriptions, tags, instances and hosts", () => {
    expect(ids({ text: "dev" })).toEqual([1, 2]);
    expect(ids({ text: "sapdb1" })).toEqual([2]);
    expect(ids({ text: "sla" })).toEqual([3]);
    expect(ids({ text: "HDV/02, qas" })).toEqual([2, 3]);
  });

  it("filters by stage and pool", () => {
    expect(ids({ stage: "-" })).toEqual([2]);
    expect(ids({ stage: "quality" })).toEqual([3]);
    expect(ids({ pool: "2" })).toEqual([1]);
    expect(ids({ pool: "-" })).toEqual([2, 3]);
  });
});
