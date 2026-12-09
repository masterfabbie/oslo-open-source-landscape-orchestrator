// Reports (Berichte): one page per list (boot.page: hosts, instances, databases, systems).

import { mount } from "../lib/mount";
import "../landscape/landscape.css";
import "../activity/activity.css";
import "../templates/templates.css";
import "../lib/forms.css";
import "./reports.css";
import type { ReportKind } from "./report";
import { ReportPage } from "./Reports";

const KINDS: ReportKind[] = ["hosts", "instances", "databases", "systems"];

mount((boot) => {
  const kind = KINDS.includes(boot.page as ReportKind) ? (boot.page as ReportKind) : "hosts";
  // A new key per page, so filters and sorting start fresh.
  return <ReportPage key={kind} kind={kind} />;
});
