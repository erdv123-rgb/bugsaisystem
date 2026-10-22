// Actual progress (Stage 2): verified Daily Logbook lines linked to PERT-CPM activities, and the
// project's planned vs. actual progress (GET/PUT /api/v1/projects/{id}/logbooks/{id}/links,
// GET /api/v1/projects/{id}/progress). The backend computes every percentage and checks every
// link; these helpers only parse its answers, suggest matches and give immediate feedback.
// No imports at runtime, so they are unit-tested directly.

export type LineLink = {
  id: string;
  link_type: "activity" | "not_activity";
  activity_code: string | null;
  quantity: number | null;
  unit: string | null;
  percent: number | null;
  /** The code is no longer in the contractor's PERT-CPM (kept, not counted). */
  activity_missing: boolean;
  entered_by: string;
  entered_at: string;
  updated_by: string;
  updated_at: string;
};

export type LogbookLine = { category: string; line_index: number; text: string; link: LineLink | null };

export type LinkableActivity = {
  code: string;
  description: string;
  unit: string | null;
  quantity: number | null;
  uses_quantity: boolean;
  /** Everything recorded so far on the activity (percent, all logbooks, this line included). */
  recorded_percent: number;
  planned_start: string;
  planned_finish: string;
};

export type LogbookLinks = {
  logbook_id: string;
  log_date: string;
  linkable: boolean;
  lines: LogbookLine[];
  activities: LinkableActivity[];
  glossary: [string, string][];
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
/** Several lines saved together (all or none). */
export function logbookLinksBatchUrl(projectId: string, logbookId: string): string {
  return `${logbookLinksUrl(projectId, logbookId)}/batch`;
}

// --- Reading the backend's answers ----------------------------------------------------------------

const isObject = (value: unknown): value is Record<string, unknown> => typeof value === "object" && value !== null && !Array.isArray(value);
const isLink = (value: unknown): value is LineLink =>
  isObject(value) && typeof value.id === "string" && (value.link_type === "activity" || value.link_type === "not_activity");
const isLine = (value: unknown): value is LogbookLine =>
  isObject(value) && typeof value.category === "string" && typeof value.line_index === "number" && typeof value.text === "string" && (value.link === null || isLink(value.link));
const isActivity = (value: unknown): value is LinkableActivity =>
  isObject(value) && typeof value.code === "string" && typeof value.description === "string" && typeof value.uses_quantity === "boolean" && typeof value.recorded_percent === "number";

export function parseLogbookLinks(raw: unknown): LogbookLinks | null {
  if (!isObject(raw) || typeof raw.logbook_id !== "string" || typeof raw.linkable !== "boolean") return null;
  const glossary = Array.isArray(raw.glossary)
    ? raw.glossary.filter((pair): pair is [string, string] => Array.isArray(pair) && pair.length === 2 && pair.every((item) => typeof item === "string"))
    : [];
  return {
    logbook_id: raw.logbook_id,
    log_date: typeof raw.log_date === "string" ? raw.log_date : "",
    linkable: raw.linkable,
    lines: Array.isArray(raw.lines) ? raw.lines.filter(isLine) : [],
    activities: Array.isArray(raw.activities) ? raw.activities.filter(isActivity) : [],
    glossary,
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
  };
}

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

// --- Match suggestions (never applied automatically) ----------------------------------------------

/** `words`: how many of the description's words are in the line (absent for a code match). */
export type MatchSuggestion = { code: string; reason: string; score: number; words?: number };

/** At least this share of the activity description's words must appear in the line. */
export const MIN_WORD_SCORE = 0.34;
const STOP_WORDS = new Set(["of", "the", "and", "for", "to", "in", "on", "at", "a", "an", "with", "w", "by", "from", "is", "are"]);
const escapeRegExp = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** Lower-case words with the glossary's abbreviations written out (e.g. "conc." -> "concrete"). */
export function normalizeWords(text: string, glossary: [string, string][] = []): string[] {
  let expanded = ` ${text} `;
  for (const [term, meaning] of glossary) {
    expanded = expanded.replace(new RegExp(`(^|[\\s(,;])${escapeRegExp(term)}(?=$|[\\s),;:])`, "gi"), (_, before: string) => `${before}${meaning}`);
  }
  return (expanded.toLowerCase().match(/[a-z0-9]+/g) ?? []).filter((word) => !STOP_WORDS.has(word));
}

/**
 * Up to three likely activities for a logbook line, best first. A code counts only when it
 * appears in the line as a separate token, case-sensitive, and contains a digit or is at least
 * 3 characters long (so a code "A" does not match the word "a"). Otherwise the share of the
 * activity description's words found in the line, glossary abbreviations written out.
 */
export function suggestMatches(text: string, activities: Pick<LinkableActivity, "code" | "description">[], glossary: [string, string][] = []): MatchSuggestion[] {
  const tokens = new Set(text.split(/[^A-Za-z0-9.\-/]+/).map((token) => token.replace(/[.,;:]+$/, "")));
  const lineWords = new Set(normalizeWords(text, glossary));
  const suggestions: MatchSuggestion[] = [];
  for (const activity of activities) {
    const codeIsDistinct = /\d/.test(activity.code) || activity.code.length >= 3;
    if (codeIsDistinct && tokens.has(activity.code)) {
      suggestions.push({ code: activity.code, reason: "code in the line", score: 2 });
      continue;
    }
    const words = [...new Set(normalizeWords(activity.description, glossary).filter((word) => word.length >= 3))];
    if (words.length === 0) continue;
    const shared = words.filter((word) => lineWords.has(word));
    const score = shared.length / words.length;
    if (score >= MIN_WORD_SCORE) suggestions.push({ code: activity.code, reason: `${shared.length} matching ${shared.length === 1 ? "word" : "words"}`, score, words: shared.length });
  }
  return suggestions.sort((a, b) => b.score - a.score || a.code.localeCompare(b.code)).slice(0, 3);
}

// --- Automatic matching (pre-selected only; the site engineer saves every link) ---------------------

/** A description match is confident with at least this share of the description's words in the line, */
export const AUTO_WORD_SCORE = 0.75;
/** ...at least this many of them, */
export const AUTO_MIN_WORDS = 2;
/** ...and this far ahead of the next activity. Weaker matches stay suggestions. */
export const AUTO_MARGIN = 0.2;

export type AutoMatch = { code: string; reason: string };

/** The activity to pre-select for a line, or null. Confident when exactly one activity code is
 *  in the line, or when one description clearly matches (see the thresholds above). */
export function autoMatch(text: string, activities: Pick<LinkableActivity, "code" | "description">[], glossary: [string, string][] = []): AutoMatch | null {
  const suggestions = suggestMatches(text, activities, glossary);
  const byCode = suggestions.filter((item) => item.words === undefined);
  if (byCode.length === 1) return { code: byCode[0].code, reason: "activity code in the line" };
  if (byCode.length > 1) return null; // several codes: the engineer chooses
  const [best, next] = suggestions;
  if (!best || best.score < AUTO_WORD_SCORE || (best.words ?? 0) < AUTO_MIN_WORDS) return null;
  if (best.score - (next?.score ?? 0) < AUTO_MARGIN - 1e-9) return null;
  return { code: best.code, reason: `${best.words} of the activity's words in the line` };
}

/** What a line's form holds: the chosen activity (or NOT_ACTIVITY), the day's accomplishment as
 *  typed, and whether the activity was pre-selected automatically and not changed since. */
export type LineDraft = { choice: string; value: string; auto: boolean };
export const NOT_ACTIVITY = "__not_activity";

/** The form of a line: its saved link, else the confident automatic match (pre-selected, with no
 *  accomplishment yet), else empty ("Not linked"). Nothing is saved by pre-selecting. */
export function initialDraft(line: LogbookLine, activities: Pick<LinkableActivity, "code" | "description">[], glossary: [string, string][] = []): LineDraft {
  const link = line.link;
  if (link?.link_type === "not_activity") return { choice: NOT_ACTIVITY, value: "", auto: false };
  if (link) return { choice: link.activity_code ?? "", value: String(link.quantity ?? link.percent ?? ""), auto: false };
  const match = autoMatch(line.text, activities, glossary);
  return match ? { choice: match.code, value: "", auto: true } : { choice: "", value: "", auto: false };
}

export const lineKey = (line: Pick<LogbookLine, "category" | "line_index">) => `${line.category}#${line.line_index}`;

/** "Save all matched lines": every line with an activity and a valid accomplishment that differs
 *  from what is saved. Lines with an activity but no (or no valid) accomplishment are left out and
 *  listed with the reason; the backend checks the whole batch again (totals across its lines). */
export function batchLinks(lines: LogbookLine[], drafts: Record<string, LineDraft>, activities: LinkableActivity[]) {
  const byCode = new Map(activities.map((activity) => [activity.code, activity]));
  const links: ReturnType<typeof buildLinkBody>[] = [];
  const incomplete: { key: string; reason: string }[] = [];
  for (const line of lines) {
    const key = lineKey(line);
    const draft = drafts[key];
    const activity = draft ? byCode.get(draft.choice) : undefined;
    if (!draft || !activity) continue;
    const issue = checkAccomplishment(activity, draft.value, line.link);
    if (issue) {
      incomplete.push({ key, reason: issue });
      continue;
    }
    const value = Number(draft.value.trim());
    const saved = line.link;
    if (saved?.link_type === "activity" && saved.activity_code === activity.code && (saved.quantity ?? saved.percent) === value) continue;
    links.push(buildLinkBody(line, { kind: "activity", activity, value }));
  }
  return { links, incomplete };
}

// --- Accomplishment input (checked again by the backend) -------------------------------------------

/** The accomplishment as a percent of the activity. */
export function shareOf(activity: Pick<LinkableActivity, "uses_quantity" | "quantity">, value: number): number {
  return activity.uses_quantity && activity.quantity ? (value / activity.quantity) * 100 : value;
}

/** The first problem with an accomplishment, or null. `current` is this line's saved link (it is replaced). */
export function checkAccomplishment(activity: LinkableActivity, input: string, current: LineLink | null): string | null {
  const text = input.trim();
  if (text === "") return activity.uses_quantity ? `Enter the quantity done that day (${activity.unit ?? "units"}).` : "Enter the percent of the activity done that day.";
  const value = Number(text);
  if (!Number.isFinite(value)) return "Enter a number.";
  if (activity.uses_quantity) {
    if (value < 0) return "Enter a quantity of 0 or more.";
  } else if (value < 0 || value > 100) return "Enter a percent from 0 to 100.";
  let already = activity.recorded_percent;
  if (current?.link_type === "activity" && current.activity_code === activity.code) {
    already -= current.quantity !== null ? shareOf(activity, current.quantity) : current.percent ?? 0;
  }
  const total = already + shareOf(activity, value);
  if (total > 100 + 1e-9) {
    const left = Math.max(100 - already, 0);
    return activity.uses_quantity && activity.quantity
      ? `Activity ${activity.code} would reach ${Number(total.toFixed(2))}%. At most ${Number(((left / 100) * activity.quantity).toFixed(2))} ${activity.unit ?? "units"} can still be recorded.`
      : `Activity ${activity.code} would reach ${Number(total.toFixed(2))}%. At most ${Number(left.toFixed(2))}% can still be recorded.`;
  }
  return null;
}

/** The request body for one line's link. */
export function buildLinkBody(line: Pick<LogbookLine, "category" | "line_index">, choice: { kind: "activity"; activity: LinkableActivity; value: number } | { kind: "not_activity" }) {
  if (choice.kind === "not_activity") return { category: line.category, line_index: line.line_index, link_type: "not_activity" };
  return {
    category: line.category,
    line_index: line.line_index,
    link_type: "activity",
    activity_code: choice.activity.code,
    ...(choice.activity.uses_quantity ? { quantity: choice.value } : { percent: choice.value }),
  };
}

/** "20 cu.m.", "15%" or "Not a PERT-CPM activity". */
export function describeLink(link: LineLink): string {
  if (link.link_type === "not_activity") return "Not a PERT-CPM activity";
  const amount = link.quantity !== null ? `${link.quantity} ${link.unit ?? "units"}` : `${link.percent ?? 0}%`;
  return `${link.activity_code}: ${amount}`;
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
};

/** Polylines for the S-curve in a plot area of width x height (0% at the bottom, 100% at the top). */
export function curveGeometry(points: CurvePoint[], width: number, height: number, asOfDay?: string): CurveGeometry {
  const step = points.length > 1 ? width / (points.length - 1) : 0;
  const xs = points.map((_, index) => Number((index * step).toFixed(2)));
  const y = (percent: number) => Number((height - (Math.min(Math.max(percent, 0), 100) / 100) * height).toFixed(2));
  const planned = points.map((point, index) => `${xs[index]},${y(point.planned)}`).join(" ");
  let lastActual = -1;
  const actual: string[] = [];
  points.forEach((point, index) => {
    if (point.actual !== null) {
      actual.push(`${xs[index]},${y(point.actual)}`);
      lastActual = index;
    }
  });
  return { planned, actual: actual.join(" "), xs, lastActual, asOf: asOfDay ? points.findIndex((point) => point.day === asOfDay) : -1 };
}

/** The curve index nearest to an x position (for the crosshair). */
export function nearestIndex(xs: number[], x: number): number {
  if (xs.length === 0) return -1;
  let best = 0;
  for (let index = 1; index < xs.length; index += 1) if (Math.abs(xs[index] - x) < Math.abs(xs[best] - x)) best = index;
  return best;
}
