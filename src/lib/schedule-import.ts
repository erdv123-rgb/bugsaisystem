// Importing the schedule from the PERT-CPM Excel/CSV file on Schedule setup. The backend reads
// the file (POST /api/v1/projects/{id}/activities/import) and returns the schedule exactly as it
// will be saved; nothing can be edited. Save sends the preview's import_hash (and the chosen file
// again) to PUT /api/v1/projects/{id}/activities, which reads the same file again. Type-only
// imports, so they are unit-tested.
import type { WorkSetting } from "./project-activities";

export type ScheduleBasis = "dependencies" | "dates" | "bar_chart";

export type ImportedActivity = {
  row_number: number;
  code: string;
  item_no: string | null;
  work_group: string | null;
  description: string;
  unit: string | null;
  quantity: number | null;
  unit_cost: number | null;
  amount: number | null;
  weight_percent: number | null;
  duration_days: number;
  predecessors: string[];
  work_setting: WorkSetting | null;
  planned_start: string;
  planned_finish: string;
  total_float: number | null;
  is_critical: boolean;
  warnings: string[];
};

export type ScheduleImport = {
  source: "baseline" | "upload";
  filename: string;
  import_hash: string;
  sheet: string | null;
  header_row: number;
  basis: ScheduleBasis;
  activities: ImportedActivity[];
  renamed_codes: string[];
  ambiguous_predecessors: string[];
  critical_path: string[] | null;
  planned_start: string;
  planned_finish: string;
  project_end_date: string;
  days_beyond_end: number;
  skipped: { row_number: number; reason: string; text: string }[];
  warnings: string[];
};

export const IMPORTABLE_EXTENSIONS = [".xlsx", ".csv"];
export const IMPORT_ACCEPT = IMPORTABLE_EXTENSIONS.join(",");

export const BASIS_LABELS: Record<ScheduleBasis, string> = {
  dependencies: "Planned dates calculated with CPM from the file's Predecessor column and No. of Days, from the project start date.",
  dates: "Planned dates from the file's Start and Finish columns. The file has no dependencies, so float and the critical path are not available.",
  bar_chart: "Planned dates from the file's bar chart (the filled cells under each period). The file has no dependencies, so float and the critical path are not available.",
};

export function scheduleImportUrl(projectId: string): string {
  return `/api/projects/${encodeURIComponent(projectId)}/activities/import`;
}

export function scheduleSaveUrl(projectId: string): string {
  return `/api/projects/${encodeURIComponent(projectId)}/activities`;
}

/** Whether a file can be imported, from its name (the backend checks again). */
export function isImportable(filename: string): boolean {
  const name = filename.toLowerCase();
  return IMPORTABLE_EXTENSIONS.some((extension) => name.endsWith(extension));
}

/** The preview request: the chosen file, or nothing for the stored baseline. */
export function importBody(file: File | null): FormData {
  const body = new FormData();
  if (file) body.append("file", file, file.name);
  return body;
}

/** The save request: the previewed file's hash, and the same chosen file again (none for the baseline). */
export function saveBody(preview: Pick<ScheduleImport, "import_hash" | "source">, file: File | null): FormData {
  const body = new FormData();
  body.append("import_hash", preview.import_hash);
  if (preview.source === "upload" && file) body.append("file", file, file.name);
  return body;
}

const isNumberOrNull = (value: unknown) => value === null || (typeof value === "number" && Number.isFinite(value));
const isStringOrNull = (value: unknown) => value === null || typeof value === "string";
const strings = (value: unknown): string[] => (Array.isArray(value) ? value.filter((item): item is string => typeof item === "string") : []);
const BASES: ScheduleBasis[] = ["dependencies", "dates", "bar_chart"];

function isActivity(row: unknown): row is ImportedActivity {
  const item = row as Partial<ImportedActivity> | null;
  return (
    !!item && typeof item.code === "string" && typeof item.description === "string" && typeof item.row_number === "number"
    && typeof item.duration_days === "number" && typeof item.planned_start === "string" && typeof item.planned_finish === "string"
    && typeof item.is_critical === "boolean" && Array.isArray(item.predecessors) && Array.isArray(item.warnings)
    && [item.item_no, item.work_group, item.unit].every(isStringOrNull)
    && [item.quantity, item.unit_cost, item.amount, item.weight_percent, item.total_float].every(isNumberOrNull)
  );
}

/** The backend's preview, or null when the answer is not what was expected. */
export function parseScheduleImport(raw: unknown): ScheduleImport | null {
  const body = raw as Partial<ScheduleImport> | null;
  if (
    !body || typeof body.filename !== "string" || typeof body.import_hash !== "string" || !Array.isArray(body.activities)
    || !BASES.includes(body.basis as ScheduleBasis) || typeof body.planned_start !== "string" || typeof body.planned_finish !== "string"
  ) return null;
  if (!body.activities.every(isActivity)) return null;
  return {
    source: body.source === "upload" ? "upload" : "baseline",
    filename: body.filename,
    import_hash: body.import_hash,
    sheet: typeof body.sheet === "string" ? body.sheet : null,
    header_row: typeof body.header_row === "number" ? body.header_row : 0,
    basis: body.basis as ScheduleBasis,
    activities: body.activities,
    renamed_codes: strings(body.renamed_codes),
    ambiguous_predecessors: strings(body.ambiguous_predecessors),
    critical_path: Array.isArray(body.critical_path) ? strings(body.critical_path) : null,
    planned_start: body.planned_start,
    planned_finish: body.planned_finish,
    project_end_date: typeof body.project_end_date === "string" ? body.project_end_date : body.planned_finish,
    days_beyond_end: typeof body.days_beyond_end === "number" ? body.days_beyond_end : 0,
    skipped: Array.isArray(body.skipped) ? body.skipped.filter((item) => typeof item?.row_number === "number" && typeof item.reason === "string") : [],
    warnings: strings(body.warnings),
  };
}

/** Rows of the preview that have something to check. */
export function flaggedCount(preview: Pick<ScheduleImport, "activities">): number {
  return preview.activities.filter((activity) => activity.warnings.length > 0).length;
}

/** "Replace the 12 saved activities…" before a save over an existing schedule; null for a first save. */
export function replaceQuestion(savedCount: number, importedCount: number): string | null {
  if (savedCount === 0) return null;
  return `Replace the ${savedCount} saved ${savedCount === 1 ? "activity" : "activities"} with the ${importedCount} imported ${importedCount === 1 ? "activity" : "activities"}? The whole schedule is replaced; progress already recorded stays linked to the activity codes.`;
}
