// Shapes of the API responses the interface uses (see landscape.py and api/schemas.py).

import type { BundleState } from "./bundle";

export type TargetType = "SYSTEM" | "INSTANCE" | "HOST";

export interface ActivityRef {
  id: number;
  kind: string;
  status: string;
}

export interface InstanceRow {
  id: number;
  label: string;
  sid: string;
  number: string;
  host: { id: number; name: string; tags: string[] };
  hostname: string;
  role: "database" | "central" | "application" | "agent";
  type: string | null;
  agent: boolean;
  status: string;
  status_checked_at: string | null;
  start_priority: string | null;
  version: string | null;
  depends_on: string[];
  // HANA: SYSTEMDB and tenants of the instance.
  databases?: DatabaseRow[];
}

export interface SystemRow {
  id: number;
  name: string;
  description: string | null;
  status: string;
  pool: { id: number; name: string } | null;
  tags: string[];
  depends_on: string[];
  activity: ActivityRef | null;
  instances: InstanceRow[];
  // Databases that are no instances (e.g. MaxDB of a content server); shown, not operated.
  databases?: DatabaseRow[];
  // Services and containers (custom instances), started and stopped with the system.
  custom_instances?: CustomInstanceRow[];
}

export interface CustomInstanceRow {
  id: number;
  label: string;
  name: string;
  kind: "service" | "container";
  target: string;
  host: { id: number; name: string };
  role: "database" | "central" | "application";
  start_priority: string | null;
  description: string | null;
  system_id: number | null;
  status: string; // colour like instances
  unit_status: string | null; // running, stopped, starting, stopping, failed
  status_checked_at: string | null;
}

export interface DatabaseRow {
  id: number;
  label: string;
  name: string;
  type: string;
  vendor: string | null;
  release: string | null;
  instance_name: string | null;
  host: { id: number; name: string };
  instance_id?: number | null;
  status: string; // colour like instances
  db_status: string; // RUNNING, STOPPED, ... of the host agent
  status_checked_at: string | null;
  components: { name: string; description: string; status: string; text: string }[];
}

export interface HostRow {
  id: number;
  name: string;
  address: string;
  reachable: boolean | null;
  hostagent_version: string | null;
  // Name from /etc/os-release if known, else the kernel (os_kernel).
  os: string | null;
  os_kernel?: string | null;
  tags: string[];
  last_discovery_at: string | null;
  last_error: string | null;
  instance_count: number;
  activity: ActivityRef | null;
  // OSLO operations on the host compared with the active bundle (lib/bundle.ts).
  bundle_state?: BundleState;
  bundle_version?: string | null;
  bundle_checked_at?: string | null;
  stage?: string | null;
  pool?: { id: number; name: string } | null;
}

export interface Parameter {
  name: string;
  label: string;
  type: "STRING" | "INTEGER" | "BOOLEAN";
  required: boolean;
  default: string | null;
  pattern: string | null;
  help: string | null;
  // Operations of the bundle: texts per language.
  labels?: Record<string, string>;
  helps?: Record<string, string>;
}

export interface OperationDef {
  key: string;
  labels: Partial<Record<TargetType, string>>;
  name: string | null;
  description: string | null;
  targets: TargetType[];
  mass: boolean;
  danger: boolean;
  custom: boolean;
  template?: boolean;
  steps?: string[];
  instance_types: string[];
  parameters: Parameter[];
  // Locks its target (custom operations may lock nothing, e.g. reading logs).
  locks?: boolean;
  // False: only as a step of an operation template.
  standalone?: boolean;
  role?: string;
  // Menu in the landscape: "Automation/Kernel", built-in ones a translation key; empty: main
  // button (built-in) or "More" (custom operations).
  category?: string;
  // An OSLO operation from the bundle: runs only on hosts with the current bundle.
  bundle?: boolean;
  // Names and descriptions per language of OSLO operations, e.g. {"de": "...", "en": "..."}.
  names?: Record<string, string>;
  descriptions?: Record<string, string>;
}

export interface Snapshot {
  user: { name: string; role: string };
  systems: SystemRow[];
  hosts: HostRow[];
  pools: { id: number; name: string }[];
  operations: OperationDef[];
}

export interface Process {
  name: string;
  description: string;
  status: string;
  text: string;
  started: string;
  elapsed: string;
  pid: number;
}

export interface ProcessList {
  status: string;
  processes: Process[];
  error: string | null;
}

export interface Activity {
  id: number;
  kind: string;
  target_type: string;
  target_label: string;
  requested_by: string | null;
  system_id: number | null;
  instance_id: number | null;
  host_id: number | null;
  parent_id: number | null;
  status: string;
  timeout_seconds: number;
  error: string | null;
  requested_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface LogEntry {
  id: number;
  timestamp: string;
  level: string;
  message: string;
  event: string | null;
  subject: string | null;
  data: Record<string, string> | null;
}

export interface ActivityDetail extends Activity {
  entries: LogEntry[];
  children: Activity[];
  options: Record<string, unknown> | null;
}

/** A step or an operation with its targets in the question before running again. */
export interface RerunItem {
  position: number | null;
  label: string; // translation key or name
  targets: string[];
}

export interface RerunPlan {
  rerun_of: number | null;
  rerun_by: number | null;
  reason: string | null; // rerun.reason.<reason>; null: possible
  restarted: boolean;
  modes: { mode: "resume" | "again"; runs: RerunItem[]; skipped: RerunItem[] }[];
}

export type OnError = "stop" | "continue" | "stop_and_start";

export interface TemplateStep {
  position: number;
  operation: string;
  name?: string | null;
  target_type: TargetType;
  // Fixed targets; empty: the selection chosen when the template starts ("$selection").
  targets: number[];
  target_labels?: { id: number; label: string | null }[];
  // Positions of the steps that must have finished first.
  after: number[];
  parameters: Record<string, string>;
  // Parameters asked for when the template starts.
  ask: string[];
  on_error: OnError;
}

export interface Template {
  id: number;
  key: string;
  name: string;
  description: string | null;
  // Type of the selection the steps without fixed targets run on; null: fixed targets only.
  selection: TargetType | null;
  role: string;
  category?: string;
  steps: TemplateStep[];
  valid: boolean;
}

export interface BuildingBlocks {
  top: string[];
  favorites: string[];
  operations: OperationDef[];
}

export interface ScheduleRow {
  id: number;
  name: string | null;
  operation: string;
  // "" for a template with fixed targets only.
  target_type: TargetType | "";
  target_ids: number[];
  parameters: Record<string, string | number | boolean>;
  recurrence: "once" | "daily" | "interval";
  run_at: string | null;
  time_of_day: string | null;
  weekdays: string;
  interval_minutes: number | null;
  enabled: boolean;
  created_by: string;
  next_run_at: string | null;
  last_run_at: string | null;
  last_activity_id: number | null;
  last_status?: string | null;
  last_error: string | null;
}
