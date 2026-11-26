// Daily Construction Logbook Sheet (SD-ECO-ECO-008): uploaded scans, their OCR extraction and
// the site engineer's review (GET/POST /api/v1/projects/{id}/logbooks ...). The backend reads
// the scan (Gemini), checks every value and decides who may do what; these helpers give
// immediate feedback in the page. Type-only imports, so they are unit-tested.
import type { Extracted } from "./forms/extracted";
import type { FormProject, LogbookData } from "./forms/form-data";
import type { ProjectDetail } from "./project-detail";

export type LogbookStatus = "needs_review" | "verified";

export type LogbookFile = { file_id: string; filename: string; content_type: string; size_bytes: number };

export type LogbookSummary = {
  id: string;
  project_id: string;
  log_date: string;
  cl_no: string | null;
  status: LogbookStatus;
  values_to_review: number;
  uploaded_by: string;
  uploaded_at: string;
  verified_by: string | null;
  verified_at: string | null;
  file: LogbookFile;
};

export type LogbookDetail = LogbookSummary & {
  data: LogbookData;
  extracted: LogbookData;
  /** The LlamaParse transcription, only for logbooks read before the scan was sent to the model directly. */
  ocr_text: string | null;
  extraction_issues: string[];
  extraction_model: string;
  reviewed_by: string | null;
  updated_at: string;
  review_threshold: number;
  /** After verifying: whether the AI matching of the activity lines to the PERT-CPM was started
   *  (it runs in the background; the panel below follows it). */
  line_matching?: "started" | "not_needed" | null;
};

/** What the site engineer reads after verifying (the AI matching never blocks the verification). */
export function verifiedMessage(lineMatching: LogbookDetail["line_matching"]): string {
  const verified = "Logbook verified. It is now part of the project's monitoring data.";
  if (lineMatching === "started") return `${verified} The service is matching its activity lines to the PERT-CPM below: approve, change or reject each match when it is done.`;
  return verified;
}

export const LOGBOOK_STATUS_LABELS: Record<LogbookStatus, string> = {
  needs_review: "Needs review",
  verified: "Verified",
};

/** Scans the backend accepts for OCR. */
export const LOGBOOK_ACCEPT = ".pdf,.jpg,.jpeg,.png";
const SCAN_EXTENSIONS = ["pdf", "jpg", "jpeg", "png"];

/** Only site engineers are offered upload, review and verify; the backend also requires project membership. */
export const canEditLogbooks = (role: string) => role === "site_engineer";
/** Contractors see no daily logbooks, scans or line links (only the progress computed from
 *  them); the backend refuses them too (LOGBOOK_VIEWER_ROLES). */
export const canViewLogbooks = (role: string) => role === "manager" || role === "site_engineer";

// --- URLs ----------------------------------------------------------------------------------------

export function logbooksUrl(projectId: string): string {
  return `/api/projects/${encodeURIComponent(projectId)}/logbooks`;
}
export function logbookUrl(projectId: string, logbookId: string): string {
  return `${logbooksUrl(projectId)}/${encodeURIComponent(logbookId)}`;
}
export function logbookFileUrl(projectId: string, logbookId: string): string {
  return `${logbookUrl(projectId, logbookId)}/file`;
}
export function logbookVerifyUrl(projectId: string, logbookId: string): string {
  return `${logbookUrl(projectId, logbookId)}/verify`;
}
export function logbooksPagePath(projectId: string): string {
  return `/dashboard/projects/${encodeURIComponent(projectId)}/logbooks`;
}
export function logbookPagePath(projectId: string, logbookId: string): string {
  return `${logbooksPagePath(projectId)}/${encodeURIComponent(logbookId)}`;
}

// --- Upload --------------------------------------------------------------------------------------

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

function isRealDate(value: string): boolean {
  if (!ISO_DATE.test(value)) return false;
  const parsed = new Date(`${value}T00:00:00Z`);
  return !Number.isNaN(parsed.getTime()) && parsed.toISOString().slice(0, 10) === value;
}

/** The first problem with the upload form, or null when it can be sent. */
export function checkLogbookUpload(logDate: string, file: { name: string; size: number } | null, today: string): string | null {
  if (!logDate) return "Enter the date of the logbook sheet.";
  if (!isRealDate(logDate)) return "Enter a valid date.";
  if (logDate > today) return "The logbook date cannot be in the future.";
  if (!file) return "Choose the scanned logbook sheet.";
  const extension = file.name.split(".").pop()?.toLowerCase() ?? "";
  if (!file.name.includes(".") || !SCAN_EXTENSIONS.includes(extension)) return "Upload the scan as a PDF, JPG or PNG file.";
  if (file.size === 0) return "The chosen file is empty.";
  return null;
}

/** The multipart body: the original scan (unchanged), its date, and whether it replaces an unverified draft. */
export function buildLogbookUpload(logDate: string, file: Blob, filename: string, replaceDraft: boolean): FormData {
  const body = new FormData();
  body.append("log_date", logDate);
  if (replaceDraft) body.append("replace_draft", "true");
  body.append("file", file, filename);
  return body;
}

// --- Reading the backend's answers ----------------------------------------------------------------

const isObject = (value: unknown): value is Record<string, unknown> => typeof value === "object" && value !== null && !Array.isArray(value);
const isExtracted = (value: unknown): value is Extracted =>
  isObject(value) && typeof value.value === "string" && typeof value.confidence === "number" && (value.suggestion === undefined || typeof value.suggestion === "string");
const blank = (): Extracted => ({ value: "", confidence: 0 });

/** A logbook's values in the LogbookData shape (missing parts become empty), or null when malformed. */
export function normalizeLogbookData(raw: unknown): LogbookData | null {
  if (!isObject(raw)) return null;
  const record = <T,>(value: unknown, keep: (item: unknown) => item is T): Record<string, T> =>
    isObject(value) ? Object.fromEntries(Object.entries(value).filter(([, item]) => keep(item))) as Record<string, T> : {};
  const list = <T,>(value: unknown, keep: (item: unknown) => item is T): T[] => (Array.isArray(value) ? value.filter(keep) : []);
  const isWeather = (item: unknown): item is LogbookData["weather"][string] => typeof item === "string";
  const isNumber = (item: unknown): item is number => typeof item === "number";
  const isEquipment = (item: unknown): item is LogbookData["equipment"][string] => isObject(item) && isExtracted(item.status) && isExtracted(item.units);
  const isOther = (item: unknown): item is LogbookData["manpowerOthers"][number] => isObject(item) && isExtracted(item.name) && isExtracted(item.count);
  const isEquipmentOther = (item: unknown): item is NonNullable<LogbookData["equipmentOthers"]>[number] => isEquipment(item) && isExtracted((item as Record<string, unknown>).name);
  const isVisitor = (item: unknown): item is LogbookData["visitors"][number] => isObject(item) && ["name", "position", "company", "gender"].every((key) => isExtracted(item[key]));
  const isLines = (item: unknown): item is Extracted[] => Array.isArray(item) && item.every(isExtracted);
  return {
    ...(raw.weatherUnread === true ? { weatherUnread: true } : {}),
    clNo: isExtracted(raw.clNo) ? raw.clNo : blank(),
    date: isExtracted(raw.date) ? raw.date : blank(),
    weather: record(raw.weather, isWeather),
    weatherConfidence: record(raw.weatherConfidence, isNumber),
    manpower: record(raw.manpower, isExtracted),
    manpowerOthers: list(raw.manpowerOthers, isOther),
    equipment: record(raw.equipment, isEquipment),
    equipmentOthers: list(raw.equipmentOthers, isEquipmentOther),
    activities: record(raw.activities, isLines),
    visitors: list(raw.visitors, isVisitor),
    concerns: record(raw.concerns, isExtracted),
  };
}

const isSummary = (item: unknown): item is LogbookSummary =>
  isObject(item) && typeof item.id === "string" && typeof item.log_date === "string" && (item.status === "needs_review" || item.status === "verified") && isObject(item.file);

export function parseLogbookList(raw: unknown): LogbookSummary[] | null {
  return Array.isArray(raw) ? raw.filter(isSummary) : null;
}

export function parseLogbookDetail(raw: unknown): LogbookDetail | null {
  if (!isSummary(raw)) return null;
  const body = raw as LogbookSummary & Record<string, unknown>;
  const data = normalizeLogbookData(body.data);
  const extracted = normalizeLogbookData(body.extracted);
  if (!data || !extracted) return null;
  return {
    ...body,
    data,
    extracted,
    ocr_text: typeof body.ocr_text === "string" && body.ocr_text ? body.ocr_text : null,
    extraction_issues: Array.isArray(body.extraction_issues) ? body.extraction_issues.filter((item): item is string => typeof item === "string") : [],
    extraction_model: typeof body.extraction_model === "string" ? body.extraction_model : "",
    reviewed_by: typeof body.reviewed_by === "string" ? body.reviewed_by : null,
    updated_at: typeof body.updated_at === "string" ? body.updated_at : body.uploaded_at,
    review_threshold: typeof body.review_threshold === "number" ? body.review_threshold : 0.8,
  };
}

// --- Review --------------------------------------------------------------------------------------

/** Labels of the values still below the threshold (the same rule as the backend's verify check). */
export function valuesNeedingReview(data: LogbookData, threshold: number): string[] {
  const pending: string[] = [];
  const check = (label: string, field: Extracted | undefined) => {
    if (field && field.confidence < threshold) pending.push(label);
  };
  check("CL No.", data.clNo);
  check("Date", data.date);
  if (data.weatherUnread) pending.push(WEATHER_UNREAD_LABEL);
  for (const [slot, confidence] of Object.entries(data.weatherConfidence)) {
    if (slot in data.weather && confidence < threshold) pending.push(`Weather ${slot}`);
  }
  for (const [role, field] of Object.entries(data.manpower)) check(`Manpower ${role}`, field);
  data.manpowerOthers.forEach((row, index) => {
    check(`Manpower others row ${index + 1} (role)`, row.name);
    check(`Manpower others row ${index + 1} (number)`, row.count);
  });
  for (const [name, row] of Object.entries(data.equipment)) {
    check(`Equipment ${name} (status)`, row.status);
    check(`Equipment ${name} (units)`, row.units);
  }
  (data.equipmentOthers ?? []).forEach((row, index) => {
    check(`Equipment others row ${index + 1} (name)`, row.name);
    check(`Equipment others row ${index + 1} (status)`, row.status);
    check(`Equipment others row ${index + 1} (units)`, row.units);
  });
  for (const [category, lines] of Object.entries(data.activities)) lines.forEach((line, index) => check(`${category}, line ${index + 1}`, line));
  data.visitors.forEach((visitor, index) => {
    for (const field of ["name", "position", "company", "gender"] as const) {
      if (visitor[field].value || field === "name") check(`Visitor ${index + 1} (${field})`, visitor[field]);
    }
  });
  for (const [label, field] of Object.entries(data.concerns)) check(label.replace(/:$/, ""), field);
  return pending;
}

/** Same label as the backend's verify check when the weather clock could not be read. */
export const WEATHER_UNREAD_LABEL = "Weather (the clock could not be read automatically)";

/** A value typed or corrected by the site engineer: checked by a person, so fully trusted. */
export const typed = (value: string): Extracted => ({ value, confidence: 1 });

/** The value as read, confirmed by the site engineer against the scan (an undecided suggestion stays offered). */
export const confirmed = (field: Extracted): Extracted =>
  hasSuggestion(field) ? { value: field.value, confidence: 1, suggestion: field.suggestion } : { value: field.value, confidence: 1 };

// --- Suggested corrections (free-text values only; the backend never puts them elsewhere) -------

/** The written words only, as the backend compares them (logbook_extraction._wording): no letter
 *  case, spacing or punctuation, "&" read as "and", a plural "s" left off ("TILE WORKS", "Tile work",
 *  "tie - works" / "Tie works" and "wire & wiring" / "wire and wiring" are the same wording). */
const wording = (text: string) =>
  text.toLowerCase().replace(/&/g, " and ").replace(/[^\p{L}\p{N}_\s]/gu, " ").split(/\s+/).filter(Boolean)
    .map((word) => (word.length > 3 && word.endsWith("s") && !word.endsWith("ss") ? word.slice(0, -1) : word)).join(" ");

/** True when the field offers a correction of written words that differs from them in more than
 *  letter case and spacing. A value of only numbers ("12") has nothing to correct. (Older logbooks
 *  may still carry such suggestions; they are not shown.) */
export const hasSuggestion = (field: Extracted | undefined): field is Extracted & { suggestion: string } =>
  field !== undefined && typeof field.suggestion === "string" && field.suggestion.trim() !== "" &&
  /\p{L}/u.test(field.value) && wording(field.suggestion) !== wording(field.value);

/** The site engineer's edit of a value; a suggestion still on offer is kept until it is decided. */
export function edited(field: Extracted | undefined, value: string): Extracted {
  return hasSuggestion(field) && field.suggestion !== value ? { value, confidence: 1, suggestion: field.suggestion } : typed(value);
}

/** The suggestion accepted by the site engineer: it becomes the value. */
export const acceptSuggestion = (field: Extracted): Extracted => (hasSuggestion(field) ? typed(field.suggestion) : { value: field.value, confidence: field.confidence });

/** The suggestion declined: the value stays as written (and as sure as it was). */
export const declineSuggestion = (field: Extracted): Extracted => ({ value: field.value, confidence: field.confidence });

/** Labels of the values with a suggestion not yet accepted or declined (dropped when the logbook is verified). */
export function openSuggestions(data: LogbookData): string[] {
  const open: string[] = [];
  data.manpowerOthers.forEach((row, index) => { if (hasSuggestion(row.name)) open.push(`Manpower others row ${index + 1} (role)`); });
  (data.equipmentOthers ?? []).forEach((row, index) => { if (hasSuggestion(row.name)) open.push(`Equipment others row ${index + 1} (name)`); });
  for (const [category, lines] of Object.entries(data.activities)) {
    lines.forEach((line, index) => { if (hasSuggestion(line)) open.push(`${category}, line ${index + 1}`); });
  }
  for (const [label, field] of Object.entries(data.concerns)) if (hasSuggestion(field)) open.push(label.replace(/:$/, ""));
  return open;
}

/** Whole numbers only (or empty), as on the form's "No." and "No. of Units" columns. */
export function countProblem(value: string): string | null {
  const text = value.trim();
  return text === "" || (/^\d{1,4}$/.test(text)) ? null : "Enter a whole number or leave it empty.";
}

/** The weather clock's hour slots: "am-0".."am-11" (outer circle), then "pm-0".."pm-11" (inner circle). */
export const WEATHER_SLOTS: string[] = ["am", "pm"].flatMap((period) => Array.from({ length: 12 }, (_, hour) => `${period}-${hour}`));

/** "am-7" -> "7-8 AM", "pm-0" -> "12-1 PM". */
export function slotLabel(slot: string): string {
  const [period, hourText] = slot.split("-");
  const hour = Number(hourText);
  const from = hour === 0 ? 12 : hour;
  return `${from}-${hour + 1} ${period === "am" ? "AM" : "PM"}`;
}

/** The project fields printed on the logbook (Project ID and Project Title); the rest are not on this form. */
export function logbookFormProject(project: Pick<ProjectDetail, "project_code" | "name" | "location" | "start_date" | "end_date" | "status">): FormProject {
  return {
    projectId: project.project_code,
    title: project.name,
    location: project.location,
    projectCost: 0,
    contractor: "",
    contractId: "",
    startDate: project.start_date,
    completionDate: project.end_date,
    status: project.status,
  };
}
