import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { CustomInstanceRow, SystemRow } from "../lib/types";
import { CustomInstanceDrawer, SystemDrawer } from "./Drawer";
import { DEV, OPERATIONS } from "./fixtures";
import { AppContext } from "./ui";

// The fixtures only have start and stop.
const RESTART = { ...OPERATIONS[1], key: "restart", labels: { INSTANCE: "op.restart", SYSTEM: "op.restart_system" } };

const t = (key: string, values?: Record<string, string | number>) => (values ? `${key}:${Object.values(values).join(",")}` : key);

function custom(id: number, name: string, status: string, host = "sapapp1"): CustomInstanceRow {
  return {
    id,
    label: name,
    name,
    kind: "container",
    target: name,
    host: { id: 9, name: host },
    role: "application",
    start_priority: null,
    description: null,
    system_id: 7,
    status,
    unit_status: status === "GREEN" ? "running" : "stopped",
    status_checked_at: null,
  };
}

function drawer(system: SystemRow) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <AppContext.Provider value={{ t, role: "admin", language: "en" }}>
        <SystemDrawer system={system} operations={[...OPERATIONS, RESTART]} onClose={() => {}} onRun={async () => {}} notify={() => {}} onOpenInstance={() => {}} />
      </AppContext.Provider>
    </QueryClientProvider>,
  );
}

describe("system drawer", () => {
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });
  vi.stubGlobal("fetch", async () => new Response("[]", { headers: { "content-type": "application/json" } }));

  it("counts services and containers and names their hosts", () => {
    drawer({ ...DEV, id: 7, name: "SCC", instances: [], custom_instances: [custom(1, "web", "GREEN", "sapweb1"), custom(2, "db", "GRAY")] });
    expect(screen.getByText("ui.members_running:1,2")).toBeTruthy();
    expect(screen.getByText("sapweb1, sapapp1")).toBeTruthy();
    // No heading for instances the system does not have.
    expect(screen.queryByText("ui.instances_in_order")).toBeNull();
  });

  it("keeps the instance wording without services", () => {
    drawer(DEV);
    expect(screen.getByText(/^ui\.instances_running:/)).toBeTruthy();
    expect(screen.getByText("ui.instances_in_order")).toBeTruthy();
  });
});

describe("highlighted button", () => {
  afterEach(cleanup);
  const highlighted = () => [...document.querySelectorAll(".oslo-main")].map((b) => b.textContent);

  it("follows the state of the system", () => {
    for (const [status, label] of [["GRAY", "op.start_system"], ["YELLOW", "op.start_system"], ["GREEN", "op.stop_system"], ["RED", "op.restart_system"]]) {
      drawer({ ...DEV, status });
      expect(highlighted()).toEqual([label]);
      cleanup();
    }
    drawer({ ...DEV, status: "UNKNOWN" });
    expect(highlighted()).toEqual([]);
  });

  it("follows the state of a service or container", () => {
    const show = (status: string) =>
      render(
        <QueryClientProvider client={new QueryClient()}>
          <AppContext.Provider value={{ t, role: "admin", language: "en" }}>
            <CustomInstanceDrawer custom={custom(1, "web", status)} system={undefined} onClose={() => {}} onOpenSystem={() => {}} notify={() => {}} />
          </AppContext.Provider>
        </QueryClientProvider>,
      );
    show("GREEN");
    expect(screen.getByRole("button", { name: "op.stop" }).className).toBe("");
    expect(screen.getByRole("button", { name: "op.start" }).className).toBe("secondary");
  });
});
