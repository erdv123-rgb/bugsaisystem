// PERT-CPM activities (GET/PUT /api/v1/projects/{id}/activities). A manager types in the
// activities of the contractor's PERT-CPM after verifying it; nothing is extracted from the
// uploaded file. These rules give immediate feedback in the editor; the backend checks
// everything again and computes the dates it stores. Type-only imports, so they are unit-tested.
import type { CpmResult } from "./forms/schedule";

/** Only managers are offered the activity editor; everyone else who can open the project views
 *  the activities (the backend checks again, PROJECT_ACTIVITY_EDITOR_ROLES). */
export const canEditActivities = (role: string) => role === "manager";

export type WorkSetting = "outdoor" | "indoor" | "mixed";

export type SavedActivity = {
  code: string;
  item_no: string | null;
  work_group: string | null;
  description: string;
  duration_days: number;
  predecessors: string[];
  unit: string | null;
  quantity: number | null;
  unit_cost: number | null;
  amount: number | null;
  work_setting: WorkSetting | null;
  planned_start: string;
  planned_finish: string;
  total_float: number;
  is_critical: boolean;
};

export type ActivitySummary = {
  activity_count: number;
  project_duration_days: number;
  planned_start: string | null;
  planned_finish: string | null;
  project_end_date: string;
  exceeds_end_date: boolean;
  days_beyond_end: number;
  critical_path: string[];
  total_amount: number | null;
  activities_with_cost: number;
};

export type ProjectActivities = {
  project_id: string;
  source: "manual";
  has_pert_cpm_file: boolean;
  entered_by: string | null;
  saved_at: string | null;
  activities: SavedActivity[];
  summary: ActivitySummary | null;
};

/** One editable row: every field as typed. */
export type ActivityRow = {
  key: string;
  code: string;
  item_no: string;
  work_group: string;
  description: string;
  duration_days: string;
  predecessors: string;
  unit: string;
  quantity: string;
  unit_cost: string;
  amount: string;
  work_setting: string;
};

export type ActivityPayload = {
  code: string;
  item_no: string | null;
  work_group: string | null;
  description: string;
  duration_days: number;
  predecessors: string[];
  unit: string | null;
  quantity: number | null;
  unit_cost: number | null;
  amount: number | null;
  work_setting: WorkSetting | null;
};

export const MAX_ACTIVITIES = 500;
export const WORK_SETTINGS: WorkSetting[] = ["outdoor", "indoor", "mixed"];
export const WORK_SETTING_LABELS: Record<WorkSetting, string> = { outdoor: "Outdoor", indoor: "Indoor", mixed: "Mixed" };
const CODE_PATTERN = /^[A-Za-z0-9][A-Za-z0-9._-]{0,19}$/;
const TEXT_FIELDS = ["code", "item_no", "work_group", "description", "duration_days", "predecessors", "unit", "quantity", "unit_cost", "amount", "work_setting"] as const;

export function activitiesUrl(projectId: string): string {
  return `/api/projects/${encodeURIComponent(projectId)}/activities`;
}

/** The manager's Schedule setup page (the activity editor and the import). */
export function scheduleSetupUrl(projectId: string): string {
  return `/dashboard/projects/${encodeURIComponent(projectId)}/schedule`;
}

export function emptyRow(key: string): ActivityRow {
  return { key, code: "", item_no: "", work_group: "", description: "", duration_days: "", predecessors: "", unit: "", quantity: "", unit_cost: "", amount: "", work_setting: "" };
}

const text = (value: string | number | null) => (value === null ? "" : String(value));

/** The saved list as editable rows (the editor starts from what was saved). */
export function rowsFromSaved(saved: SavedActivity[]): ActivityRow[] {
  return saved.map((activity, index) => ({
    key: `saved-${index}`,
    code: activity.code,
    item_no: text(activity.item_no),
    work_group: text(activity.work_group),
    description: activity.description,
    duration_days: String(activity.duration_days),
    predecessors: activity.predecessors.join(", "),
    unit: text(activity.unit),
    quantity: text(activity.quantity),
    unit_cost: text(activity.unit_cost),
    amount: text(activity.amount),
    work_setting: text(activity.work_setting),
  }));
}

/** "A, B1 C" -> ["A", "B1", "C"] (commas or spaces; repeated codes once). */
export function parsePredecessors(value: string): string[] {
  return [...new Set(value.split(/[\s,;]+/).map((code) => code.trim()).filter(Boolean))];
}

const isBlank = (row: ActivityRow) => TEXT_FIELDS.every((field) => !row[field].trim());

function optionalNumber(value: string): number | null | "invalid" {
  const trimmed = value.trim().replace(/,/g, "");
  if (!trimmed) return null;
  const number = Number(trimmed);
  return Number.isFinite(number) && number >= 0 ? number : "invalid";
}

type Built = { ok: true; activities: ActivityPayload[] } | { ok: false; message: string };

/** The PUT body, or the first problem to fix. Completely empty rows are ignored. */
export function buildActivityPayload(rows: ActivityRow[]): Built {
  const filled = rows.filter((row) => !isBlank(row));
  if (filled.length === 0) return { ok: false, message: "Enter at least one activity." };
  if (filled.length > MAX_ACTIVITIES) return { ok: false, message: `Enter at most ${MAX_ACTIVITIES} activities.` };
  const activities: ActivityPayload[] = [];
  const seen = new Set<string>();
  for (const [index, row] of filled.entries()) {
    const code = row.code.trim();
    const where = code ? `Activity ${code}` : `Row ${index + 1}`;
    if (!code) return { ok: false, message: `${where}: enter an activity code (for example A or B1).` };
    if (!CODE_PATTERN.test(code)) return { ok: false, message: `${where}: the code may use letters, numbers, dots, dashes and underscores (up to 20 characters, no spaces).` };
    if (seen.has(code)) return { ok: false, message: `Activity code ${code} is used more than once. Each activity needs a unique code.` };
    seen.add(code);
    const description = row.description.trim();
    if (!description) return { ok: false, message: `${where}: enter the activity name.` };
    if (description.length > 500) return { ok: false, message: `${where}: the activity name is too long (500 characters at most).` };
    const durationText = row.duration_days.trim();
    if (!/^\d+$/.test(durationText) || Number(durationText) > 3650) return { ok: false, message: `${where}: enter the duration in whole days (0 to 3650).` };
    const predecessors = parsePredecessors(row.predecessors);
    const badPredecessor = predecessors.find((predecessor) => !CODE_PATTERN.test(predecessor));
    if (badPredecessor) return { ok: false, message: `${where}: "${badPredecessor}" is not a valid activity code.` };
    const quantity = optionalNumber(row.quantity);
    const unitCost = optionalNumber(row.unit_cost);
    let amount = optionalNumber(row.amount);
    if (quantity === "invalid" || unitCost === "invalid" || amount === "invalid") return { ok: false, message: `${where}: quantity, unit cost and amount must be numbers of 0 or more.` };
    if (quantity !== null && unitCost !== null) {
      const computed = Math.round(quantity * unitCost * 100) / 100;
      if (amount === null) amount = computed;
      else if (Math.abs(amount - computed) > 0.01) return { ok: false, message: `${where}: the amount does not match quantity × unit cost (${formatAmount(computed)}).` };
    }
    const setting = row.work_setting.trim();
    if (setting && !WORK_SETTINGS.includes(setting as WorkSetting)) return { ok: false, message: `${where}: choose outdoor, indoor or mixed.` };
    activities.push({
      code,
      item_no: row.item_no.trim() || null,
      work_group: row.work_group.trim() || null,
      description,
      duration_days: Number(durationText),
      predecessors,
      unit: row.unit.trim() || null,
      quantity,
      unit_cost: unitCost,
      amount,
      work_setting: (setting || null) as WorkSetting | null,
    });
  }
  return { ok: true, activities };
}

const DAY_MS = 24 * 60 * 60 * 1000;
function addDays(isoDate: string, days: number): string {
  const [year, month, day] = isoDate.split("-").map(Number);
  return new Date(Date.UTC(year, month - 1, day) + days * DAY_MS).toISOString().slice(0, 10);
}
const daysBetween = (from: string, to: string) => Math.round((Date.parse(`${to}T00:00:00Z`) - Date.parse(`${from}T00:00:00Z`)) / DAY_MS);

/** Planned dates as the backend computes them (a milestone falls on the day its predecessors finish). */
export function plannedDates(projectStart: string, es: number, ef: number): { start: string; finish: string } {
  if (ef === es) {
    const day = addDays(projectStart, Math.max(es - 1, 0));
    return { start: day, finish: day };
  }
  return { start: addDays(projectStart, es), finish: addDays(projectStart, ef - 1) };
}

export type ScheduleReview =
  | {
      ok: true;
      durationDays: number;
      plannedFinish: string;
      exceedsEnd: boolean;
      daysBeyondEnd: number;
      criticalPath: string[];
      totalAmount: number | null;
      withCost: number;
      dates: Record<string, { start: string; finish: string; critical: boolean; totalFloat: number }>;
    }
  | { ok: false; message: string };

/** What the contractor reviews before saving: the CPM result (from computeCpm) on the project's dates. */
export function reviewSchedule(activities: ActivityPayload[], cpm: CpmResult, projectStart: string, projectEnd: string): ScheduleReview {
  if (!cpm.ok) return { ok: false, message: cpm.error };
  const plannedFinish = addDays(projectStart, Math.max(cpm.projectDuration - 1, 0));
  const beyond = Math.max(daysBetween(projectEnd, plannedFinish), 0);
  const dates: Record<string, { start: string; finish: string; critical: boolean; totalFloat: number }> = {};
  for (const activity of activities) {
    const timing = cpm.timings[activity.code];
    dates[activity.code] = { ...plannedDates(projectStart, timing.es, timing.ef), critical: timing.critical, totalFloat: timing.totalFloat };
  }
  const order = cpm.order;
  const criticalPath = order.filter((code) => cpm.timings[code].critical).sort((a, b) => cpm.timings[a].es - cpm.timings[b].es || order.indexOf(a) - order.indexOf(b));
  const costs = activities.map((activity) => activity.amount).filter((amount): amount is number => amount !== null);
  return {
    ok: true,
    durationDays: cpm.projectDuration,
    plannedFinish,
    exceedsEnd: beyond > 0,
    daysBeyondEnd: beyond,
    criticalPath,
    totalAmount: costs.length ? Math.round(costs.reduce((sum, amount) => sum + amount, 0) * 100) / 100 : null,
    withCost: costs.length,
    dates,
  };
}

export function formatAmount(value: number): string {
  return value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

/** The saved list as returned by the backend, or null when the answer is not what was expected. */
export function parseProjectActivities(data: unknown): ProjectActivities | null {
  const body = data as Partial<ProjectActivities> | null;
  if (!body || typeof body.project_id !== "string" || !Array.isArray(body.activities)) return null;
  return {
    project_id: body.project_id,
    source: "manual",
    has_pert_cpm_file: body.has_pert_cpm_file === true,
    entered_by: typeof body.entered_by === "string" ? body.entered_by : null,
    saved_at: typeof body.saved_at === "string" ? body.saved_at : null,
    activities: body.activities.filter((activity) => typeof activity?.code === "string" && typeof activity.planned_start === "string"),
    summary: body.summary ?? null,
  };
}
