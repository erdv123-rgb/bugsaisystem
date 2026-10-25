// The project's progress in the official PERT-CPM layout (GET /api/v1/projects/{id}/progress/sheet).
// The backend computes every number (services/progress_sheet.py): planned from the baseline,
// actual only from the verified daily logbooks. These helpers only parse its answer and place
// what it gives (a bar's position inside a period cell). No imports at runtime, so they are
// unit-tested directly.

/** Empty rows of the blank form before a schedule exists (as on the blank PERT-CPM under Forms). */
export const BLANK_SHEET = { rows: 18, manpower: 6, equipment: 4 } as const;

export type SheetPeriod ={ label: string; start: string; end: string; start_day: number; end_day: number; has_actual: boolean };

export type SheetWorkDay = {
  log_date: string;
  day: number;
  weather_factor: number;
  heavy_rain_hours: number;
  /** Percentage points of the activity earned that day. */
  credit: number;
  completed: boolean;
  /** The approved logbook lines (empty for those who do not see the logbooks). */
  lines: string[];
};

export type SheetRow = {
  code: string;
  item_no: string | null;
  work_group: string | null;
  description: string;
  unit: string | null;
  quantity: number | null;
  unit_cost: number | null;
  amount: number | null;
  weight_percent: number;
  duration_days: number;
  planned_start: string;
  planned_finish: string;
  start_day: number;
  /** Exclusive. */
  end_day: number;
  is_critical: boolean;
  late_critical: boolean;
  actual_percent: number;
  completed_on: string | null;
  /** Percentage points of the project per period. */
  planned_periods: number[];
  /** null: the period is after the latest verified logbook (blank, not 0). */
  actual_periods: (number | null)[];
  work_days: SheetWorkDay[];
};

export type SheetResource = { name: string; periods: (number | null)[] };

export type ProgressSheet = {
  available: boolean;
  /** The original PERT-CPM file is uploaded. */
  has_baseline: boolean;
  /** Without a schedule: why none was read from the baseline (the backend's words). */
  schedule_problem: string | null;
  project_name: string;
  location: string;
  duration_days: number;
  project_start: string;
  project_end: string;
  total_days: number;
  weighting: "amount" | "duration" | null;
  latest_verified_date: string | null;
  verified_logbooks: number;
  total_cost: number | null;
  periods_from_file: boolean;
  schedule_source: string | null;
  shows_logbook_lines: boolean;
  periods: SheetPeriod[];
  rows: SheetRow[];
  planned_percent: number[];
  planned_cumulative: number[];
  planned_amount: number[] | null;
  planned_amount_cumulative: number[] | null;
  actual_percent: (number | null)[];
  actual_cumulative: (number | null)[];
  actual_amount: (number | null)[] | null;
  actual_amount_cumulative: (number | null)[] | null;
  manpower: SheetResource[];
  equipment: SheetResource[];
  logbook_days: number[];
};

const isObject = (value: unknown): value is Record<string, unknown> => typeof value === "object" && value !== null && !Array.isArray(value);
const list = (value: unknown) => (Array.isArray(value) ? value : []);
const isPeriod = (value: unknown): value is SheetPeriod =>
  isObject(value) && typeof value.label === "string" && typeof value.start_day === "number" && typeof value.end_day === "number" && typeof value.has_actual === "boolean";
const isRow = (value: unknown): value is SheetRow =>
  isObject(value) && typeof value.code === "string" && typeof value.description === "string" && typeof value.start_day === "number" &&
  typeof value.end_day === "number" && Array.isArray(value.planned_periods) && Array.isArray(value.actual_periods) && Array.isArray(value.work_days);
const isResource = (value: unknown): value is SheetResource => isObject(value) && typeof value.name === "string" && Array.isArray(value.periods);

export function parseProgressSheet(raw: unknown): ProgressSheet | null {
  if (!isObject(raw) || typeof raw.available !== "boolean" || typeof raw.project_name !== "string") return null;
  const numbers = (value: unknown) => list(value).map((item) => (typeof item === "number" ? item : null));
  const optional = (value: unknown) => (Array.isArray(value) ? numbers(value) : null);
  return {
    available: raw.available,
    has_baseline: raw.has_baseline === true,
    schedule_problem: typeof raw.schedule_problem === "string" ? raw.schedule_problem : null,
    project_name: raw.project_name,
    location: typeof raw.location === "string" ? raw.location : "",
    duration_days: typeof raw.duration_days === "number" ? raw.duration_days : 0,
    project_start: typeof raw.project_start === "string" ? raw.project_start : "",
    project_end: typeof raw.project_end === "string" ? raw.project_end : "",
    total_days: typeof raw.total_days === "number" ? raw.total_days : 0,
    weighting: raw.weighting === "amount" || raw.weighting === "duration" ? raw.weighting : null,
    latest_verified_date: typeof raw.latest_verified_date === "string" ? raw.latest_verified_date : null,
    verified_logbooks: typeof raw.verified_logbooks === "number" ? raw.verified_logbooks : 0,
    total_cost: typeof raw.total_cost === "number" ? raw.total_cost : null,
    periods_from_file: raw.periods_from_file === true,
    schedule_source: typeof raw.schedule_source === "string" ? raw.schedule_source : null,
    shows_logbook_lines: raw.shows_logbook_lines === true,
    periods: list(raw.periods).filter(isPeriod),
    rows: list(raw.rows).filter(isRow),
    planned_percent: numbers(raw.planned_percent).map((value) => value ?? 0),
    planned_cumulative: numbers(raw.planned_cumulative).map((value) => value ?? 0),
    planned_amount: optional(raw.planned_amount)?.map((value) => value ?? 0) ?? null,
    planned_amount_cumulative: optional(raw.planned_amount_cumulative)?.map((value) => value ?? 0) ?? null,
    actual_percent: numbers(raw.actual_percent),
    actual_cumulative: numbers(raw.actual_cumulative),
    actual_amount: optional(raw.actual_amount),
    actual_amount_cumulative: optional(raw.actual_amount_cumulative),
    manpower: list(raw.manpower).filter(isResource),
    equipment: list(raw.equipment).filter(isResource),
    logbook_days: numbers(raw.logbook_days).map((value) => value ?? 0),
  };
}

/** Whether any work day (an approved logbook match) is counted yet; before the first one the
 *  sheet shows "—" under each item and leaves the ACTUAL rows blank, never 0%. */
export const sheetHasWorkDays = (sheet: Pick<ProgressSheet, "rows">) => sheet.rows.some((row) => row.work_days.length > 0);

/** The item rows with a group heading row before each change of work group (as on the form). */
export function sheetLines(rows: SheetRow[]): ({ kind: "group"; label: string } | { kind: "item"; row: SheetRow })[] {
  const lines: ({ kind: "group"; label: string } | { kind: "item"; row: SheetRow })[] = [];
  let group: string | null = null;
  for (const row of rows) {
    if (row.work_group && row.work_group !== group) lines.push({ kind: "group", label: row.work_group });
    group = row.work_group;
    lines.push({ kind: "item", row });
  }
  return lines;
}

/** The part of [from, to) (sheet days) inside a period, as CSS left and width percentages of the period cell; null when none. */
export function segment(from: number, to: number, period: Pick<SheetPeriod, "start_day" | "end_day">): { left: string; width: string } | null {
  const start = Math.max(from, period.start_day);
  const end = Math.min(to, period.end_day);
  const days = period.end_day - period.start_day;
  if (end <= start || days <= 0) return null;
  const percent = (value: number) => `${Number(((value / days) * 100).toFixed(3))}%`;
  return { left: percent(start - period.start_day), width: percent(end - start) };
}

/** A period column's width: proportional to its days (at least a readable minimum). */
export const periodWidth = (period: Pick<SheetPeriod, "start_day" | "end_day">) => Math.max(72, (period.end_day - period.start_day) * 4);

/** "12.5%", or "" for a blank value (after the latest verified logbook). */
export function sheetPercent(value: number | null): string {
  return value === null ? "" : `${Number(value.toFixed(2))}%`;
}

/** "1,234,567.89", or "" when blank. */
export function sheetMoney(value: number | null): string {
  return value === null ? "" : value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

/** One work day in words: "5 of 10 working hours of heavy rain: +5% of the activity". */
export function workDayNote(day: SheetWorkDay): string {
  const credit = `+${Number(day.credit.toFixed(2))}% of the activity`;
  if (day.completed) return "approved as completed: the activity counts as 100%";
  if (day.heavy_rain_hours === 0) return `full working day: ${credit}`;
  return `${day.heavy_rain_hours} of 10 working hours of heavy rain: ${credit}`;
}
