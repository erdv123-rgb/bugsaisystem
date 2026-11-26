// Editing the saved PERT-CPM schedule on Schedule setup (managers only; PUT
// /api/projects/{id}/activities/edit). The table edits text; this file turns the rows into the
// request and back, and checks them first (the backend checks again and rebuilds the planned
// dates: CPM again when the dates come from dependencies, otherwise the typed dates). Type-only
// imports, so these helpers are unit-tested.

import type { SavedActivity, ScheduleSource, WorkSetting } from "./project-activities";

export type ActivityRow = {
  /** Stable key for React (rows can be added and removed). */
  key: string;
  code: string;
  item_no: string;
  work_group: string;
  description: string;
  unit: string;
  quantity: string;
  unit_cost: string;
  amount: string;
  duration_days: string;
  /** Codes separated by commas. */
  predecessors: string;
  work_setting: WorkSetting | "";
  planned_start: string;
  planned_finish: string;
};

export type EditPayload = {
  activities: {
    code: string; item_no: string | null; work_group: string | null; description: string; unit: string | null;
    quantity: number | null; unit_cost: number | null; amount: number | null; duration_days: number; predecessors: string[];
    work_setting: WorkSetting | null; planned_start: string | null; planned_finish: string | null;
  }[];
};

/** Dates come from CPM (dependencies) for these sources; otherwise the manager types them. */
export function datesFromCpm(source: ScheduleSource | null): boolean {
  return source === "import_cpm" || source === "manual";
}

export function editActivitiesUrl(projectId: string): string {
  return `/api/projects/${encodeURIComponent(projectId)}/activities/edit`;
}

const text = (value: string | number | null | undefined) => (value === null || value === undefined ? "" : String(value));

export function rowsFromActivities(activities: SavedActivity[]): ActivityRow[] {
  return activities.map((activity, index) => ({
    key: `saved-${index}-${activity.code}`,
    code: activity.code, item_no: text(activity.item_no), work_group: text(activity.work_group), description: activity.description,
    unit: text(activity.unit), quantity: text(activity.quantity), unit_cost: text(activity.unit_cost), amount: text(activity.amount),
    duration_days: text(activity.duration_days), predecessors: activity.predecessors.join(", "),
    work_setting: activity.work_setting ?? "", planned_start: activity.planned_start, planned_finish: activity.planned_finish,
  }));
}

let counter = 0;

/** A blank row (its code suggested from the row count; the manager can change it). */
export function blankRow(rows: ActivityRow[], workGroup = ""): ActivityRow {
  counter += 1;
  const used = new Set(rows.map((row) => row.code));
  let number = rows.length + 1;
  while (used.has(`N${number}`)) number += 1;
  const last = rows.at(-1);
  return {
    key: `new-${counter}`, code: `N${number}`, item_no: "", work_group: workGroup || last?.work_group || "", description: "", unit: "",
    quantity: "", unit_cost: "", amount: "", duration_days: "1", predecessors: "", work_setting: "",
    planned_start: last?.planned_start ?? "", planned_finish: last?.planned_finish ?? "",
  };
}

/** A typed number ("1,234.50" allowed), null when blank, or NaN when it is not a number. */
export function parseNumber(value: string): number | null {
  const cleaned = value.replace(/,/g, "").trim();
  if (cleaned === "") return null;
  const number = Number(cleaned);
  return Number.isFinite(number) ? number : Number.NaN;
}

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

/** The request to save, or what to fix first (the backend checks again). */
export function editPayload(rows: ActivityRow[], source: ScheduleSource | null): { ok: true; payload: EditPayload } | { ok: false; message: string } {
  if (rows.length === 0) return { ok: false, message: "The schedule needs at least one activity." };
  const cpm = datesFromCpm(source);
  const codes = rows.map((row) => row.code.trim());
  const activities: EditPayload["activities"] = [];
  for (const [index, row] of rows.entries()) {
    const code = codes[index];
    const label = code ? `Activity ${code}` : `Row ${index + 1}`;
    if (!code) return { ok: false, message: `Row ${index + 1} needs a code.` };
    if (code.length > 20) return { ok: false, message: `${label}: the code can be at most 20 characters.` };
    if (codes.indexOf(code) !== index) return { ok: false, message: `Each activity needs its own code: ${code} is used more than once.` };
    if (!row.description.trim()) return { ok: false, message: `${label} needs a description.` };
    const days = parseNumber(row.duration_days);
    if (days === null || !Number.isInteger(days) || days < 0) return { ok: false, message: `${label}: enter No. of Days as a whole number (0 or more).` };
    const costs = { quantity: parseNumber(row.quantity), unit_cost: parseNumber(row.unit_cost), amount: parseNumber(row.amount) };
    for (const [name, value] of Object.entries(costs)) {
      if (value !== null && (Number.isNaN(value) || value < 0)) {
        return { ok: false, message: `${label}: enter the ${name.replace("_", " ")} as a number (0 or more), or leave it blank.` };
      }
    }
    const predecessors = [...new Set(row.predecessors.split(/[,;\s]+/).map((item) => item.trim()).filter(Boolean))];
    const unknown = predecessors.find((item) => item === code || !codes.includes(item));
    if (unknown) return { ok: false, message: `${label} depends on "${unknown}", which is not another activity's code.` };
    if (!cpm) {
      if (!ISO_DATE.test(row.planned_start) || !ISO_DATE.test(row.planned_finish)) return { ok: false, message: `${label} needs a planned start and finish.` };
      if (row.planned_finish < row.planned_start) return { ok: false, message: `${label}: the planned finish is before the start.` };
    }
    const optional = (value: string) => value.trim() || null;
    activities.push({
      code, item_no: optional(row.item_no), work_group: optional(row.work_group), description: row.description.trim(), unit: optional(row.unit),
      quantity: costs.quantity, unit_cost: costs.unit_cost, amount: costs.amount, duration_days: days, predecessors,
      work_setting: row.work_setting || null, planned_start: cpm ? null : row.planned_start, planned_finish: cpm ? null : row.planned_finish,
    });
  }
  return { ok: true, payload: { activities } };
}

/** The total contract amount of the rows (an empty amount counts as quantity x unit cost). */
export function rowsTotal(rows: ActivityRow[]): number {
  return rows.reduce((sum, row) => {
    const amount = parseNumber(row.amount);
    if (amount !== null && !Number.isNaN(amount)) return sum + amount;
    const quantity = parseNumber(row.quantity), unitCost = parseNumber(row.unit_cost);
    return quantity !== null && unitCost !== null && !Number.isNaN(quantity) && !Number.isNaN(unitCost) ? sum + quantity * unitCost : sum;
  }, 0);
}
