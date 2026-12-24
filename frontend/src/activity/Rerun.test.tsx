import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AppContext } from "../landscape/ui";
import type { RerunPlan } from "../lib/types";
import { RerunLinks, RerunPanel } from "./Rerun";

const t = (key: string) => key;
const step = (position: number, label: string, ...targets: string[]) => ({ position, label, targets });
const PLAN: RerunPlan = {
  rerun_of: null,
  rerun_by: null,
  reason: null,
  restarted: false,
  modes: [
    { mode: "resume", skipped: [step(1, "op.stop_system", "DEV")], runs: [step(2, "Copy kernel", "sapapp1")] },
    { mode: "again", skipped: [], runs: [step(1, "op.stop_system", "DEV"), step(2, "Copy kernel", "sapapp1")] },
  ],
};

function show(node: React.ReactNode) {
  render(<AppContext.Provider value={{ t, role: "operator", language: "en" }}>{node}</AppContext.Provider>);
}

describe("run again", () => {
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it("continues at the failure unless the beginning is chosen", async () => {
    const sent: unknown[] = [];
    vi.stubGlobal("fetch", async (path: string, init: RequestInit) => {
      sent.push([path, JSON.parse(String(init.body))]);
      return new Response(JSON.stringify({ id: 9 }), { status: 202 });
    });
    const started = vi.fn();
    show(<RerunPanel activityId={5} plan={PLAN} onClose={() => {}} onStarted={started} />);
    expect(screen.getByText("rerun.skipped")).toBeTruthy();
    fireEvent.click(screen.getByText("rerun.start"));
    await waitFor(() => expect(started).toHaveBeenCalledWith(9));
    fireEvent.click(screen.getByLabelText("rerun.mode.again"));
    expect(screen.queryByText("rerun.skipped")).toBeNull();
    expect(sent).toEqual([["/api/activities/5/rerun", { mode: "resume" }]]);
  });

  it("shows a refusal and why continuing is not possible", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ detail: "Activity 7 is still running" }), { status: 409 }));
    show(<RerunPanel activityId={5} plan={{ ...PLAN, restarted: true, modes: [PLAN.modes[1]] }} onClose={() => {}} onStarted={() => {}} />);
    expect(screen.getByText("rerun.restarted")).toBeTruthy();
    expect(screen.queryByRole("radio")).toBeNull();
    fireEvent.click(screen.getByText("rerun.start"));
    expect((await screen.findByRole("alert")).textContent).toBe("Activity 7 is still running");
  });

  it("links the other runs and names only reasons that matter", () => {
    show(<RerunLinks rerunOf={3} plan={{ ...PLAN, rerun_by: 8, reason: "again", modes: [] }} />);
    expect(screen.getByText("A100003").getAttribute("href")).toBe("/activities/3");
    expect(screen.getByText("A100008")).toBeTruthy();
    expect(screen.queryByText("rerun.reason.again")).toBeNull();
    cleanup();
    show(<RerunLinks rerunOf={null} plan={{ ...PLAN, reason: "role", modes: [] }} />);
    expect(screen.getByText("rerun.reason.role")).toBeTruthy();
  });
});
