import { describe, expect, it } from "vitest";
import { type Column, NO_FILTERS, compareText, countBy, filterRows, hostIds, oldest, sortRows, toCsv, versionList } from "./report";

interface R {
  id: number;
  pool: { id: number; name: string } | null;
  stage: string | null;
  name: string;
  kernel: string;
  count: number;
}

const rows: R[] = [
  { id: 1, pool: { id: 1, name: "ERP" }, stage: "production", name: "sapapp1", kernel: "7.53 PL1100", count: 10 },
  { id: 2, pool: null, stage: null, name: "sapdb1", kernel: "", count: 2 },
  { id: 3, pool: { id: 1, name: "ERP" }, stage: "development", name: "sapapp2", kernel: "7.53 PL900", count: 1 },
];
const name: Column<R> = { key: "name", label: "n", text: (r) => r.name };
const kernel: Column<R> = { key: "kernel", label: "k", text: (r) => r.kernel, group: true };
const count: Column<R> = { key: "count", label: "c", text: (r) => String(r.count), numeric: true };
const columns = [name, kernel, count];

describe("reports", () => {
  it("compares versions like numbers, empty last", () => {
    expect(compareText("7.53 PL900", "7.53 PL1100")).toBeLessThan(0);
    expect(compareText("", "7.53")).toBeGreaterThan(0);
  });

  it("filters by text, pool, stage and the value of a column", () => {
    const ids = (f: Partial<typeof NO_FILTERS>) => filterRows(rows, columns, { ...NO_FILTERS, ...f }).map((r) => r.id);
    expect(ids({ text: "sapapp pl900" })).toEqual([3]);
    expect(ids({ pool: "ERP" })).toEqual([1, 3]);
    expect(ids({ pool: "-" })).toEqual([2]);
    expect(ids({ stage: "-" })).toEqual([2]);
    expect(ids({ stage: "production" })).toEqual([1]);
    expect(ids({ column: { key: "kernel", value: "" } })).toEqual([2]);
  });

  it("sorts versions and numbers, empty values stay last", () => {
    expect(sortRows(rows, kernel, false).map((r) => r.id)).toEqual([3, 1, 2]);
    expect(sortRows(rows, kernel, true).map((r) => r.id)).toEqual([1, 3, 2]);
    expect(sortRows(rows, count, false).map((r) => r.id)).toEqual([3, 2, 1]);
    expect(sortRows(rows, undefined, false)).toBe(rows);
  });

  it("counts per value", () => {
    expect(countBy(rows, kernel)).toEqual([
      { version: "7.53 PL900", count: 1 },
      { version: "7.53 PL1100", count: 1 },
      { version: "", count: 1 },
    ]);
  });

  it("writes CSV with semicolons, quotes and no formulas", () => {
    const tricky: R[] = [{ ...rows[0], name: 'a;"b"', kernel: "=1+1" }];
    const csv = toCsv(tricky, [name, kernel], (c) => c.label.toUpperCase());
    expect(csv).toBe('﻿N;K\r\n"a;""b""";\'=1+1\r\n');
  });

  it("finds the oldest time and the hosts behind the rows", () => {
    expect(oldest([null, "2026-12-09T10:00:00+00:00", "2026-12-08T10:00:00+00:00"])).toBe("2026-12-08T10:00:00+00:00");
    expect(oldest([null])).toBeNull();
    const host = { id: 7, name: "h" };
    expect(hostIds("hosts", rows)).toEqual([1, 2, 3]);
    expect(hostIds("instances", [{ id: 1, pool: null, stage: null, host } as never, { id: 2, pool: null, stage: null, host } as never])).toEqual([7]);
    expect(hostIds("systems", [{ id: 1, pool: null, stage: null, host_ids: [3, 1] } as never])).toEqual([1, 3]);
  });

  it("lists versions with counts only when they differ", () => {
    expect(versionList([{ version: "7.53 PL1100", count: 3 }])).toBe("7.53 PL1100");
    expect(versionList([{ version: "a", count: 2 }, { version: "b", count: 1 }])).toBe("a (2), b (1)");
  });
});
