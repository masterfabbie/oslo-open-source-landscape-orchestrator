import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import type { HostRow } from "../lib/types";
import { HostsTable } from "./HostsTable";
import { SNAPSHOT } from "./fixtures";
import { AppContext } from "./ui";

afterEach(cleanup);

it("shows state and version of the OSLO operations per host", () => {
  const checked = "2026-12-02T10:00:00+00:00";
  const [a, b] = SNAPSHOT.hosts;
  const rows: HostRow[] = [
    { ...a, id: 1, name: "one", bundle_state: "outdated", bundle_version: "1.0.0", bundle_checked_at: checked },
    { ...b, id: 2, name: "two", bundle_state: "missing", bundle_version: "none", bundle_checked_at: checked },
    { ...b, id: 3, name: "three", bundle_state: "unknown", bundle_version: null, bundle_checked_at: null },
  ];
  render(
    <AppContext.Provider value={{ t: (key) => key, role: "admin", language: "en" }}>
      <HostsTable rows={rows} selection={{ kind: "HOST", ids: [] }} onSelect={() => {}} onOpen={() => {}} openId={null} />
    </AppContext.Provider>,
  );
  const outdated = screen.getByText("bundle.state.outdated").parentElement!;
  expect(outdated.textContent).toBe("bundle.state.outdated 1.0.0");
  expect(outdated.title).toContain("bundle.checked");
  expect(screen.getByText("bundle.state.missing").parentElement!.textContent).toBe("bundle.state.missing");
  expect(screen.getByText("bundle.state.unknown").parentElement!.title).toBe("");
});
