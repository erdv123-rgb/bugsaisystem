// Importing the item table of the PERT-CPM Excel/CSV file into the Schedule setup editor
// (POST /api/v1/projects/{id}/activities/import). The backend only reads the file; these helpers
// turn its rows into editor rows and list what the manager should check. Nothing is saved until
// the manager clicks Save. Type-only imports, so they are unit-tested.
import type { ActivityRow } from "./project-activities";

export type ImportedActivityRow = {
  row_number: number;
  item_no: string | null;
  work_group: string | null;
  description: string;
  unit: string | null;
  quantity: number | null;
  unit_cost: number | null;
  amount: number | null;
  weight_percent: number | null;
  duration_days: number | null;
  predecessors: string[];
  notes: string[];
};

export type ScheduleImport = {
  source: "baseline" | "upload";
  filename: string;
  sheet: string | null;
  header_row: number;
  columns: string[];
  has_predecessors: boolean;
  rows: ImportedActivityRow[];
  skipped: { row_number: number; reason: string; text: string }[];
  warnings: string[];
};

/** What the editor keeps from an import besides the rows: the file's wt% and notes per row key. */
export type ImportInfo = Omit<ScheduleImport, "rows"> & { weights: Record<string, number | null>; notes: Record<string, string[]> };

export const IMPORTABLE_EXTENSIONS = [".xlsx", ".csv"];
export const IMPORT_ACCEPT = IMPORTABLE_EXTENSIONS.join(",");

export function scheduleImportUrl(projectId: string): string {
  return `/api/projects/${encodeURIComponent(projectId)}/activities/import`;
}

/** Whether a file can be imported, from its name (the backend checks again). */
export function isImportable(filename: string): boolean {
  const name = filename.toLowerCase();
  return IMPORTABLE_EXTENSIONS.some((extension) => name.endsWith(extension));
}

const isNumberOrNull = (value: unknown) => value === null || (typeof value === "number" && Number.isFinite(value));
const isStringOrNull = (value: unknown) => value === null || typeof value === "string";

/** The backend's preview, or null when the answer is not what was expected. */
export function parseScheduleImport(raw: unknown): ScheduleImport | null {
  const body = raw as Partial<ScheduleImport> | null;
  if (!body || typeof body.filename !== "string" || !Array.isArray(body.rows) || typeof body.header_row !== "number") return null;
  const rows = body.rows.filter(
    (row): row is ImportedActivityRow =>
      !!row && typeof row.description === "string" && typeof row.row_number === "number" && isStringOrNull(row.item_no) && isStringOrNull(row.work_group)
      && isStringOrNull(row.unit) && Array.isArray(row.predecessors) && Array.isArray(row.notes)
      && [row.quantity, row.unit_cost, row.amount, row.weight_percent, row.duration_days].every(isNumberOrNull),
  );
  if (rows.length !== body.rows.length) return null;
  return {
    source: body.source === "upload" ? "upload" : "baseline",
    filename: body.filename,
    sheet: typeof body.sheet === "string" ? body.sheet : null,
    header_row: body.header_row,
    columns: Array.isArray(body.columns) ? body.columns.filter((column) => typeof column === "string") : [],
    has_predecessors: body.has_predecessors === true,
    rows,
    skipped: Array.isArray(body.skipped) ? body.skipped.filter((item) => typeof item?.row_number === "number" && typeof item.reason === "string") : [],
    warnings: Array.isArray(body.warnings) ? body.warnings.filter((item) => typeof item === "string") : [],
  };
}

/** An activity code from an item number: "1.1" stays, "(a)" -> "a", "Item 3" -> "Item3"; "" when nothing usable. */
export function codeFromItemNo(itemNo: string | null): string {
  return (itemNo ?? "").replace(/[^A-Za-z0-9._-]/g, "").replace(/^[^A-Za-z0-9]+/, "").slice(0, 20);
}

/** A, B, ... Z, AA, AB, ... for rows without an item number. */
export function letterCode(index: number): string {
  let code = "";
  for (let n = index + 1; n > 0; n = Math.floor((n - 1) / 26)) code = String.fromCharCode(65 + ((n - 1) % 26)) + code;
  return code;
}

const numberText = (value: number | null) => (value === null ? "" : String(Math.round(value * 1e6) / 1e6));

/** Editor rows for the imported table, plus the file's wt% and notes per row key. Codes come from
 *  the item numbers (A, B, C... when missing); predecessors given as item numbers become codes. */
export function rowsFromImport(imported: ScheduleImport, keyPrefix: string): { rows: ActivityRow[]; info: ImportInfo } {
  const codes = imported.rows.map((row) => codeFromItemNo(row.item_no));
  const used = new Set(codes.filter(Boolean));
  let next = 0;
  for (const [index, code] of codes.entries()) {
    if (code) continue;
    while (used.has(letterCode(next))) next += 1;
    codes[index] = letterCode(next);
    used.add(codes[index]);
  }
  const codeByItem = new Map<string, string>();
  imported.rows.forEach((row, index) => {
    if (row.item_no && !codeByItem.has(row.item_no)) codeByItem.set(row.item_no, codes[index]);
  });

  const weights: Record<string, number | null> = {};
  const notes: Record<string, string[]> = {};
  const rows = imported.rows.map((row, index) => {
    const key = `${keyPrefix}-${index}`;
    weights[key] = row.weight_percent;
    notes[key] = row.notes;
    const predecessors = row.predecessors.map((item) => codeByItem.get(item) ?? (codeFromItemNo(item) || item));
    return {
      key,
      code: codes[index],
      item_no: row.item_no ?? "",
      work_group: row.work_group ?? "",
      description: row.description,
      duration_days: numberText(row.duration_days),
      predecessors: [...new Set(predecessors)].join(", "),
      unit: row.unit ?? "",
      quantity: numberText(row.quantity),
      unit_cost: numberText(row.unit_cost),
      amount: numberText(row.amount),
      work_setting: "",
    };
  });
  const { source, filename, sheet, header_row, columns, has_predecessors, skipped, warnings } = imported;
  return { rows, info: { source, filename, sheet, header_row, columns, has_predecessors, skipped, warnings, weights, notes } };
}

const toNumber = (value: string): number | null => {
  const text = value.trim().replace(/,/g, "");
  if (!text) return null;
  const number = Number(text);
  return Number.isFinite(number) ? number : null;
};
const money = (value: number) => value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** wt% must add up to 100% within this many percentage points. */
export const WEIGHT_TOLERANCE = 0.5;

/** What the manager should check before saving, per row key and for the whole table. Recomputed
 *  as the rows are edited (the file's wt% stays as imported). */
export function importWarnings(rows: ActivityRow[], info: ImportInfo): { byKey: Record<string, string[]>; summary: string[] } {
  const byKey: Record<string, string[]> = {};
  const add = (key: string, message: string) => (byKey[key] ??= []).push(message);
  const counts = new Map<string, number>();
  for (const row of rows) if (row.code.trim()) counts.set(row.code.trim(), (counts.get(row.code.trim()) ?? 0) + 1);

  for (const row of rows) {
    for (const note of info.notes[row.key] ?? []) add(row.key, note);
    const days = row.duration_days.trim();
    if (!days) add(row.key, "No. of days is missing.");
    else if (!/^\d+$/.test(days)) add(row.key, "No. of days must be whole days.");
    const quantity = toNumber(row.quantity);
    const unitCost = toNumber(row.unit_cost);
    const amount = toNumber(row.amount);
    if (quantity !== null && unitCost !== null && amount !== null) {
      const computed = Math.round(quantity * unitCost * 100) / 100;
      if (Math.abs(amount - computed) > 0.01) {
        add(row.key, `Amount ${money(amount)} is not quantity × unit cost (${money(computed)}). Correct one of them, or clear the unit cost to keep the amount as a lump sum.`);
      }
    }
    if ((counts.get(row.code.trim()) ?? 0) > 1) add(row.key, `Code ${row.code.trim()} is used by more than one row.`);
  }

  const summary: string[] = [];
  const present = rows.filter((row) => row.key in info.weights);
  const weights = present.map((row) => info.weights[row.key]).filter((weight): weight is number => weight !== null);
  if (weights.length > 0) {
    const total = Math.round(weights.reduce((sum, weight) => sum + weight, 0) * 100) / 100;
    const missing = present.length - weights.length;
    if (Math.abs(total - 100) > WEIGHT_TOLERANCE) summary.push(`The wt% of the imported rows adds up to ${total}%, not 100%.`);
    if (missing > 0) summary.push(`${missing} imported ${missing === 1 ? "row has" : "rows have"} no wt%.`);
  }
  const flagged = Object.keys(byKey).length;
  if (flagged > 0) summary.push(`${flagged} ${flagged === 1 ? "row needs" : "rows need"} checking (see the Check column).`);
  return { byKey, summary };
}

/** Rows that already hold something (the import replaces them after the manager confirms). */
export function filledRowCount(rows: ActivityRow[]): number {
  return rows.filter((row) => row.code.trim() || row.description.trim() || row.predecessors.trim()).length;
}
