// Actual progress: the AI's matches of verified Daily Logbook lines to PERT-CPM activities, the
// site engineer's approvals, and the project's planned vs. actual progress
// (GET/PUT /api/v1/projects/{id}/logbooks/{id}/links, POST .../matches, GET .../progress). The
// backend matches the lines, computes every percentage and checks every approval; these helpers
// only parse its answers and shape the requests. Nothing is typed in: an approved match makes the
// logbook date a work day of the activity. No imports at runtime, so they are unit-tested directly.

/** The site engineer's approved match of a line. */
export type LineLink = {
  id: string;
  link_type: "activity" | "not_activity";
  activity_code: string | null;
  /** The line says the activity was completed, and that was approved (100% from this date). */
  completed: boolean;
  /** The code is no longer in the PERT-CPM (kept, not counted). */
  activity_missing: boolean;
  /** The quantity done that day, in unit (the activity's PERT-CPM unit); null: estimated from the work day. */
  quantity?: number | null;
  unit?: string | null;
  entered_by: string;
  entered_at: string;
  updated_by: string;
  updated_at: string;
};

export type MatchCategory = "proposed" | "needs_review" | "unmatched";
export type MatchingStatus = "idle" | "running" | "done" | "failed";
export type MatchDecision = "pending" | "approved" | "changed" | "rejected" | "not_activity";

/** The AI's proposal for a line: only a proposal until the site engineer approves it. */
export type LineMatch = {
  activity_code: string | null;
  confidence: number;
  reason: string;
  status_hint: "started" | "ongoing" | "completed" | null;
  /** From the backend's threshold: "proposed" at or above it, "needs_review" below, "unmatched" without an activity. */
  category: MatchCategory;
  decision: MatchDecision;
  decided_by: string | null;
  model: string;
};

export type LogbookLine = {
  category: string;
  line_index: number;
  text: string;
  /** The line's own text says the activity was completed (only then can a completion be approved). */
  states_completion: boolean;
  match: LineMatch | null;
  link: LineLink | null;
  /** The last matching failed for this line's batch ("Match again" redoes only these lines). */
  match_failed: boolean;
};

export type LinkableActivity = {
  code: string; description: string; work_group: string | null; planned_start: string; planned_finish: string;
  /** The PERT-CPM quantity and unit (the quantity done on a line is entered in this unit). */
  unit?: string | null; quantity?: number | null;
};

export type LogbookLinks = {
  logbook_id: string;
  log_date: string;
  linkable: boolean;
  /** The AI has matched the lines (false: it failed, or the logbook was verified before matching existed). */
  matched: boolean;
  /** The AI matching runs in the background: the page polls while it is "running". */
  matching_status: MatchingStatus;
  /** Why the last matching failed, in plain language (only when "failed"). */
  matching_error: string | null;
  match_threshold: number;
  lines: LogbookLine[];
  activities: LinkableActivity[];
};

export type ProgressStatus = "far_ahead" | "ahead" | "on_track" | "behind" | "critical";

export type ActivityProgress = {
  code: string;
  description: string;
  weight_percent: number;
  is_critical: boolean;
  planned_start: string;
  planned_finish: string;
  planned_percent: number;
  actual_percent: number;
  slippage: number;
  actual_start: string | null;
  actual_finish: string | null;
  last_progress_date: string | null;
  forecast_finish: string | null;
  delay_days: number;
  late_critical: boolean;
  /** Verified logbook dates with an approved match (estimated progress). */
  work_days: number;
  /** An approved completion: the activity counts as 100% from this date. */
  completed_on: string | null;
};

/** actual: null after the latest verified logbook. logbook: a verified logbook of this date exists. */
export type CurvePoint = { day: string; planned: number; actual: number | null; logbook: boolean };

export type ProjectProgress = {
  available: boolean;
  as_of: string;
  weighting: "amount" | "duration" | null;
  planned_percent: number | null;
  actual_percent: number | null;
  slippage: number | null;
  status: ProgressStatus | null;
  thresholds: { far_ahead: number; ahead: number; behind: number; critical: number };
  verified_logbooks: number;
  last_verified_date: string | null;
  activities: ActivityProgress[];
  curve: CurvePoint[];
  orphaned: { code: string; work_days: number; last_date: string }[];
  /** Verified logbooks whose lines were never matched (matching runs only on request); empty for contractors. */
  unmatched_logbooks: { id: string; log_date: string }[];
  /** The uploaded SWA the actual starts from (its total on its date, plus the site-log work after it), or null. */
  swa: { as_of: string; actual_percent: number; filename: string } | null;
};

/** Only site engineers are offered linking; the backend also requires project membership. */
export const canRecordProgress = (role: string) => role === "site_engineer";

// --- URLs ----------------------------------------------------------------------------------------

export function logbookLinksUrl(projectId: string, logbookId: string): string {
  return `/api/projects/${encodeURIComponent(projectId)}/logbooks/${encodeURIComponent(logbookId)}/links`;
}
export function logbookLinkUrl(projectId: string, logbookId: string, linkId: string): string {
  return `${logbookLinksUrl(projectId, logbookId)}/${encodeURIComponent(linkId)}`;
}
/** Several lines approved together (all or none). */
export function logbookLinksBatchUrl(projectId: string, logbookId: string): string {
  return `${logbookLinksUrl(projectId, logbookId)}/batch`;
}
/** Run the AI matching ("Match lines" / "Match again"). */
export function logbookMatchesUrl(projectId: string, logbookId: string): string {
  return `/api/projects/${encodeURIComponent(projectId)}/logbooks/${encodeURIComponent(logbookId)}/matches`;
}
/** Reject a line's AI match. */
export function logbookRejectUrl(projectId: string, logbookId: string): string {
  return `${logbookMatchesUrl(projectId, logbookId)}/reject`;
}
/** The "Match to PERT-CPM" panel (with "Match lines") on a verified logbook's page. */
export const MATCH_LINES_ANCHOR = "match-lines";
export function matchLinesPath(projectId: string, logbookId: string): string {
  return `/dashboard/projects/${encodeURIComponent(projectId)}/logbooks/${encodeURIComponent(logbookId)}#${MATCH_LINES_ANCHOR}`;
}

// --- Reading the backend's answers ----------------------------------------------------------------

const isObject = (value: unknown): value is Record<string, unknown> => typeof value === "object" && value !== null && !Array.isArray(value);
const isLink = (value: unknown): value is LineLink =>
  isObject(value) && typeof value.id === "string" && (value.link_type === "activity" || value.link_type === "not_activity") && typeof value.completed === "boolean";
const MATCH_CATEGORIES: MatchCategory[] = ["proposed", "needs_review", "unmatched"];
const isMatch = (value: unknown): value is LineMatch =>
  isObject(value) && (value.activity_code === null || typeof value.activity_code === "string") && typeof value.confidence === "number" &&
  typeof value.reason === "string" && MATCH_CATEGORIES.includes(value.category as MatchCategory) && typeof value.decision === "string";
const isLine = (value: unknown): value is LogbookLine =>
  isObject(value) && typeof value.category === "string" && typeof value.line_index === "number" && typeof value.text === "string" &&
  typeof value.states_completion === "boolean" && (value.link === null || isLink(value.link)) && (value.match === null || isMatch(value.match));
const isActivity = (value: unknown): value is LinkableActivity =>
  isObject(value) && typeof value.code === "string" && typeof value.description === "string";
const MATCHING_STATUSES: MatchingStatus[] = ["idle", "running", "done", "failed"];

export function parseLogbookLinks(raw: unknown): LogbookLinks | null {
  if (!isObject(raw) || typeof raw.logbook_id !== "string" || typeof raw.linkable !== "boolean") return null;
  const status = MATCHING_STATUSES.includes(raw.matching_status as MatchingStatus) ? (raw.matching_status as MatchingStatus) : "idle";
  return {
    logbook_id: raw.logbook_id,
    log_date: typeof raw.log_date === "string" ? raw.log_date : "",
    linkable: raw.linkable,
    matched: raw.matched === true,
    matching_status: status,
    matching_error: status === "failed" && typeof raw.matching_error === "string" ? raw.matching_error : null,
    match_threshold: typeof raw.match_threshold === "number" ? raw.match_threshold : 0.75,
    lines: Array.isArray(raw.lines) ? raw.lines.filter(isLine).map((line) => ({ ...line, match_failed: line.match_failed === true })) : [],
    activities: Array.isArray(raw.activities) ? raw.activities.filter(isActivity) : [],
  };
}

const STATUSES: ProgressStatus[] = ["far_ahead", "ahead", "on_track", "behind", "critical"];
const isPoint = (value: unknown): value is CurvePoint =>
  isObject(value) && typeof value.day === "string" && typeof value.planned === "number" && (value.actual === null || typeof value.actual === "number") &&
  typeof value.logbook === "boolean";
const isActivityProgress = (value: unknown): value is ActivityProgress =>
  isObject(value) && typeof value.code === "string" && typeof value.planned_percent === "number" && typeof value.actual_percent === "number";

export function parseProjectProgress(raw: unknown): ProjectProgress | null {
  if (!isObject(raw) || typeof raw.available !== "boolean" || typeof raw.as_of !== "string") return null;
  const number = (value: unknown) => (typeof value === "number" ? value : null);
  const thresholds = isObject(raw.thresholds) ? raw.thresholds : {};
  return {
    available: raw.available,
    as_of: raw.as_of,
    weighting: raw.weighting === "amount" || raw.weighting === "duration" ? raw.weighting : null,
    planned_percent: number(raw.planned_percent),
    actual_percent: number(raw.actual_percent),
    slippage: number(raw.slippage),
    status: STATUSES.includes(raw.status as ProgressStatus) ? (raw.status as ProgressStatus) : null,
    thresholds: {
      far_ahead: number(thresholds.far_ahead) ?? 15,
      ahead: number(thresholds.ahead) ?? 5,
      behind: number(thresholds.behind) ?? -5,
      critical: number(thresholds.critical) ?? -15,
    },
    verified_logbooks: number(raw.verified_logbooks) ?? 0,
    last_verified_date: typeof raw.last_verified_date === "string" ? raw.last_verified_date : null,
    activities: Array.isArray(raw.activities) ? raw.activities.filter(isActivityProgress) : [],
    curve: Array.isArray(raw.curve) ? raw.curve.filter(isPoint) : [],
    orphaned: Array.isArray(raw.orphaned)
      ? raw.orphaned.filter((item): item is ProjectProgress["orphaned"][number] => isObject(item) && typeof item.code === "string")
      : [],
    unmatched_logbooks: Array.isArray(raw.unmatched_logbooks)
      ? raw.unmatched_logbooks.filter(
          (item): item is ProjectProgress["unmatched_logbooks"][number] => isObject(item) && typeof item.id === "string" && typeof item.log_date === "string",
        )
      : [],
    swa: isObject(raw.swa) && typeof raw.swa.as_of === "string" && typeof raw.swa.actual_percent === "number"
      ? { as_of: raw.swa.as_of, actual_percent: raw.swa.actual_percent, filename: typeof raw.swa.filename === "string" ? raw.swa.filename : "" }
      : null,
  };
}

// --- Before the first approved logbook match ---------------------------------------------------------

/** Whether any work day (an approved logbook match) is counted yet. Before the first one the
 *  actual values are shown as "—" or blank, never as 0%; the backend's numbers are unchanged. */
export const hasApprovedWorkDays = (progress: Pick<ProjectProgress, "activities"> & Partial<Pick<ProjectProgress, "swa">>) =>
  Boolean(progress.swa) || progress.activities.some((activity) => activity.work_days > 0);

/** Where the actual comes from: the uploaded SWA (and the site logs after it), or the site logs alone. */
export function actualSourceText(progress: Pick<ProjectProgress, "swa" | "verified_logbooks" | "last_verified_date">, formatDate: (iso: string) => string): string {
  const logs = `${progress.verified_logbooks} verified${progress.last_verified_date ? `, latest ${formatDate(progress.last_verified_date)}` : ""}`;
  if (progress.swa) {
    return `Actual progress: the SWA as of ${formatDate(progress.swa.as_of)} (${progress.swa.actual_percent.toFixed(2)}%), plus the approved work in the verified daily logbooks after that date (${logs}).`;
  }
  return `Actual progress is estimated only from verified daily logbooks (${logs}); upload the SWA to use its measured accomplishment.`;
}

/** The S-curve with the planned line only: no actual line and no logbook dots. */
export const plannedOnly = (points: CurvePoint[]): CurvePoint[] => points.map((point) => ({ ...point, actual: null, logbook: false }));

/** Shown instead of the actual figures before the first approved logbook match. */
export const NO_APPROVED_LOGBOOK = "No approved logbook yet";

// --- Labels ----------------------------------------------------------------------------------------

export const PROGRESS_STATUS_LABELS: Record<ProgressStatus, string> = {
  far_ahead: "Far ahead",
  ahead: "Ahead",
  on_track: "On track",
  behind: "Behind schedule",
  critical: "Critically behind",
};

/** The status thresholds in words (the backend's constants). */
export function statusRule(thresholds: ProjectProgress["thresholds"]): string {
  return (
    `Far ahead at ${formatSigned(thresholds.far_ahead)} percentage points or more, ahead at ${formatSigned(thresholds.ahead)} or more; ` +
    `behind at ${formatSigned(thresholds.behind)} or worse, critical at ${formatSigned(thresholds.critical)} or worse.`
  );
}

export const WEIGHTING_LABELS: Record<"amount" | "duration", string> = {
  amount: "Weighted by planned amount (every activity has an amount)",
  duration: "Weighted by duration (not every activity has an amount)",
};

export function formatPercent(value: number | null): string {
  return value === null ? "—" : `${Number(value.toFixed(2))}%`;
}

/** Slippage with its sign: "+2.5", "−13.33" (a true minus sign), "0". */
export function formatSigned(value: number): string {
  const text = String(Number(Math.abs(value).toFixed(2)));
  return value > 0 ? `+${text}` : value < 0 ? `−${text}` : "0";
}

/** One line for a project card: "Behind schedule · planned 40% · actual 30% · slippage −10",
 *  or why there is nothing to show (nothing is filled in). */
export function progressSummary(progress: ProjectProgress | { error: string }): { text: string; status: ProgressStatus | null } {
  if ("error" in progress) return { text: "Progress could not be loaded", status: null };
  if (!progress.available || progress.actual_percent === null || progress.planned_percent === null || progress.slippage === null || progress.status === null) {
    return { text: "Progress not available yet", status: null };
  }
  return {
    text: `${PROGRESS_STATUS_LABELS[progress.status]} · planned ${formatPercent(progress.planned_percent)} · actual ${formatPercent(progress.actual_percent)} · slippage ${formatSigned(progress.slippage)}`,
    status: progress.status,
  };
}

// --- The site engineer's decisions on the AI's matches (checked again by the backend) -----------------

export const lineKey = (line: Pick<LogbookLine, "category" | "line_index">) => `${line.category}#${line.line_index}`;

/** The activity chosen for a line before anything is saved: its approved link, else the AI's
 *  proposal still waiting for a decision (pre-selected, never saved by itself), else nothing.
 *  An older "not a PERT-CPM activity" link has no activity, so nothing is chosen. */
export function initialChoice(line: Pick<LogbookLine, "link" | "match">): string {
  if (line.link) return line.link.link_type === "activity" ? line.link.activity_code ?? "" : "";
  const match = line.match;
  return match && match.decision === "pending" && match.activity_code ? match.activity_code : "";
}

/** "92%" (the model's own confidence, not a measured accuracy). */
export const formatConfidence = (confidence: number) => `${Math.round(confidence * 100)}%`;

/** What the line counts for now, in words. */
export function lineState(line: Pick<LogbookLine, "link" | "match">): string {
  const { link, match } = line;
  if (link?.link_type === "not_activity") return "Not a PERT-CPM activity";
  if (link) return `Approved: ${link.activity_code}${link.completed ? ", completed" : ""}`;
  if (!match) return "Not matched yet";
  if (match.decision === "rejected") return "Match rejected: not counted";
  if (match.category === "unmatched") return "No matching PERT-CPM activity found";
  return `${match.category === "proposed" ? "Proposed" : "Needs review"}: ${match.activity_code} (${formatConfidence(match.confidence)} confidence)`;
}

/** The request body approving a line as work on an activity (optionally its stated completion).
 *  A line that is not PERT-CPM work is rejected instead. */
export function buildLinkBody(line: Pick<LogbookLine, "category" | "line_index">, choice: { code: string; completed: boolean; quantity?: number | null }) {
  const body = { category: line.category, line_index: line.line_index, link_type: "activity", activity_code: choice.code, completed: choice.completed };
  // The quantity done that day (measured progress); left out: estimated from the work day.
  return choice.quantity === undefined || choice.quantity === null ? body : { ...body, quantity: choice.quantity };
}

/** The typed quantity done: null when blank, or a message when it is not a number of 0 or more. */
export function quantityInput(text: string): { ok: true; value: number | null } | { ok: false; message: string } {
  const cleaned = text.replace(/,/g, "").trim();
  if (cleaned === "") return { ok: true, value: null };
  const value = Number(cleaned);
  return Number.isFinite(value) && value >= 0 ? { ok: true, value } : { ok: false, message: "Enter the quantity done as a number (0 or more), or leave it blank." };
}

/** "45 sq.m. done" / "estimated from the work day" for an approved line. */
export function quantityLabel(link: Pick<LineLink, "quantity" | "unit"> | null): string {
  if (!link || link.quantity === null || link.quantity === undefined) return "estimated from the work day (no quantity entered)";
  return `${link.quantity.toLocaleString("en-US", { maximumFractionDigits: 3 })}${link.unit ? ` ${link.unit}` : ""} done (measured)`;
}

/** "Approve all proposed": the lines whose AI match is at or above the threshold and still waits
 *  for a decision. A stated completion is never approved in bulk (approve it on its line). */
export function proposedBatch(lines: LogbookLine[]) {
  return lines
    .filter((line) => !line.link && line.match?.category === "proposed" && line.match.decision === "pending" && line.match.activity_code)
    .map((line) => buildLinkBody(line, { code: line.match?.activity_code ?? "", completed: false }));
}

/** The request body of a line (reject its match). */
export const lineBody = (line: Pick<LogbookLine, "category" | "line_index">) => ({ category: line.category, line_index: line.line_index });

// --- The AI matching, run in the background by the backend ------------------------------------------

/** While the matching runs, the panel reads the lines again this often. */
export const MATCHING_POLL_MS = 3000;
export const MATCHING_RUNNING = "Matching lines with the PERT-CPM…";
/** Under a line whose batch failed (the reason is in the panel's matching error). */
export const LINE_MATCH_FAILED = "The service could not match this line.";
const MATCHING_FAILED = "The matching service failed. Try again, or choose each line's activity yourself.";

/** What the panel shows about the matching: running (with the polling), failed with its reason
 *  and "Match again", or nothing (done: the proposals are on the lines; idle: never run). */
export function matchingView(links: Pick<LogbookLinks, "matched" | "matching_status" | "matching_error">): {
  running: boolean;
  message: string;
  error: string;
  button: "Match lines" | "Match again";
} {
  const running = links.matching_status === "running";
  const failed = links.matching_status === "failed";
  return {
    running,
    message: running ? MATCHING_RUNNING : "",
    error: failed ? links.matching_error || MATCHING_FAILED : "",
    button: links.matched || failed ? "Match again" : "Match lines",
  };
}

// --- S-curve geometry ----------------------------------------------------------------------------------

export type CurveGeometry = {
  planned: string; // SVG polyline points
  actual: string;
  /** x of each point, for the crosshair. */
  xs: number[];
  /** Index of the last point with an actual value (-1 if none). */
  lastActual: number;
  /** Index of the as-of date in the curve (-1 if outside). */
  asOf: number;
  /** The actual line's points on verified logbook dates (x, y), marked with a dot. */
  logbooks: [number, number][];
};

/** Polylines for the S-curve in a plot area of width x height (0% at the bottom, 100% at the top). */
export function curveGeometry(points: CurvePoint[], width: number, height: number, asOfDay?: string): CurveGeometry {
  const step = points.length > 1 ? width / (points.length - 1) : 0;
  const xs = points.map((_, index) => Number((index * step).toFixed(2)));
  const y = (percent: number) => Number((height - (Math.min(Math.max(percent, 0), 100) / 100) * height).toFixed(2));
  const planned = points.map((point, index) => `${xs[index]},${y(point.planned)}`).join(" ");
  let lastActual = -1;
  const actual: string[] = [];
  const logbooks: [number, number][] = [];
  points.forEach((point, index) => {
    if (point.actual !== null) {
      actual.push(`${xs[index]},${y(point.actual)}`);
      lastActual = index;
      if (point.logbook) logbooks.push([xs[index], y(point.actual)]);
    }
  });
  return { planned, actual: actual.join(" "), xs, lastActual, asOf: asOfDay ? points.findIndex((point) => point.day === asOfDay) : -1, logbooks };
}

/** The curve index nearest to an x position (for the crosshair). */
export function nearestIndex(xs: number[], x: number): number {
  if (xs.length === 0) return -1;
  let best = 0;
  for (let index = 1; index < xs.length; index += 1) if (Math.abs(xs[index] - x) < Math.abs(xs[best] - x)) best = index;
  return best;
}

/** The activities whose code or description contains every word typed in the search box (case and
 * spaces ignored; "steel 40" finds "Reinforcing Steel (Deformed), Grade 40"). The chosen activity
 * always stays in the list so the dropdown keeps showing it. */
export function searchActivities<T extends { code: string; description: string }>(activities: T[], query: string, chosen = ""): T[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length === 0) return activities;
  return activities.filter((item) => {
    if (item.code === chosen) return true;
    const text = `${item.code} ${item.description}`.toLowerCase();
    return words.every((word) => text.includes(word));
  });
}
