// Main dashboard feeds and the PERT-CPM revision workflow: types, labels, URLs and form
// rules (type-only imports, so they are unit-tested). The backend decides who may see
// what: alerts are for managers (every project), site engineers and contractors (their own
// projects); notifications for contractors only.

import type { ActivityAtRisk } from "./weather";

// --- Alerts --------------------------------------------------------------------------------

export type AlertKind = "pert_cpm_uploaded" | "plan_change_confirmed" | "slippage_behind" | "slippage_critical" | "weather_storm" | "weather_heat";

/** The progress card's figures as of today; actual progress counts verified logbooks only. */
export type SlippageFacts = {
  as_of: string;
  planned_percent: number;
  actual_percent: number;
  slippage: number;
  latest_verified_date: string | null;
  verified_logbooks: number;
};

export type WeatherFacts = {
  forecast_date: string;
  conditions: string[];
  weather_code: number | null;
  temperature_max: number;
  apparent_temperature_max: number | null;
  precipitation_sum: number | null;
  wind_speed_max: number | null;
  wind_gusts_max: number | null;
  activities: ActivityAtRisk[];
  has_schedule: boolean;
  fetched_at: string;
  stale: boolean;
};

export type DashboardAlert = {
  id: string;
  kind: AlertKind;
  title: string;
  project_id: string;
  project_name: string;
  project_code: string;
  event_date: string;
  source: { file_id: string | null; filename: string | null; revision_id: string | null; revision_number: number | null };
  status: string;
  detail: string | null;
  actor: string | null;
  /** Set for the slippage kinds. */
  slippage: SlippageFacts | null;
  /** Set for the weather kinds. */
  weather: WeatherFacts | null;
};

export type AlertProject = { project_id: string; project_name: string; project_code: string };
export type DashboardAlerts = { alerts: DashboardAlert[]; weather_unavailable: AlertProject[] };

export const ALERT_KIND_LABELS: Record<AlertKind, string> = {
  pert_cpm_uploaded: "New PERT-CPM file",
  plan_change_confirmed: "Confirmed plan change",
  slippage_behind: "Slippage",
  slippage_critical: "Critical slippage",
  weather_storm: "Severe weather",
  weather_heat: "Extreme heat",
};

const isAlertKind = (kind: unknown): kind is AlertKind => typeof kind === "string" && Object.prototype.hasOwnProperty.call(ALERT_KIND_LABELS, kind);
export const isSlippageKind = (kind: AlertKind) => kind === "slippage_behind" || kind === "slippage_critical";
export const isWeatherKind = (kind: AlertKind) => kind === "weather_storm" || kind === "weather_heat";

function validSlippage(value: unknown): value is SlippageFacts {
  const facts = value as Partial<SlippageFacts> | null;
  return !!facts && typeof facts.as_of === "string" && [facts.planned_percent, facts.actual_percent, facts.slippage].every((n) => typeof n === "number");
}

function validWeather(value: unknown): value is WeatherFacts {
  const facts = value as Partial<WeatherFacts> | null;
  return !!facts && typeof facts.forecast_date === "string" && Array.isArray(facts.conditions) && Array.isArray(facts.activities);
}

/** The Alerts from GET /api/v1/alerts; unknown kinds and alerts missing their facts are left out. */
export function parseAlerts(data: unknown): DashboardAlerts | null {
  const body = data as { alerts?: unknown; weather_unavailable?: unknown } | null;
  if (!body || !Array.isArray(body.alerts)) return null;
  const alerts: DashboardAlert[] = [];
  for (const raw of body.alerts as Partial<DashboardAlert>[]) {
    if (typeof raw?.id !== "string" || !isAlertKind(raw.kind) || typeof raw.project_id !== "string" || typeof raw.event_date !== "string") continue;
    const slippage = isSlippageKind(raw.kind) ? (validSlippage(raw.slippage) ? raw.slippage : undefined) : null;
    const weather = isWeatherKind(raw.kind) ? (validWeather(raw.weather) ? raw.weather : undefined) : null;
    if (slippage === undefined || weather === undefined) continue;
    alerts.push({ ...(raw as DashboardAlert), slippage, weather });
  }
  const unavailable = Array.isArray(body.weather_unavailable)
    ? (body.weather_unavailable as Partial<AlertProject>[]).filter((item): item is AlertProject => typeof item?.project_id === "string" && typeof item.project_name === "string")
    : [];
  return { alerts, weather_unavailable: unavailable };
}

/** Whole days from one "YYYY-MM-DD" date to a later one (null when either is not a date). */
export function daysBetween(from: string, to: string): number | null {
  const day = (value: string) => {
    const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
    return match ? Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3])) : null;
  };
  const [start, end] = [day(from), day(to)];
  return start === null || end === null ? null : Math.round((end - start) / 86_400_000);
}

/** The Note of a slippage alert, with dates written by formatDate ("Apr 7, 2026"): no verified
 *  logbook at all, or a latest one 2 or more days before the as-of date; null otherwise. */
export function slippageNote(facts: SlippageFacts, formatDate: (value: string) => string): string | null {
  if (!facts.latest_verified_date) return "No verified logbooks yet: actual progress counts verified logbooks only.";
  const gap = daysBetween(facts.latest_verified_date, facts.as_of);
  if (gap === null || gap < 2) return null;
  return `The latest verified logbook is from ${formatDate(facts.latest_verified_date)}, ${gap} days before ${formatDate(facts.as_of)}: days without a verified logbook add no actual progress.`;
}

/** "Revision 2 · plan.pdf", "plan.pdf", or "" when the source is unknown. */
export function alertSourceLabel(source: DashboardAlert["source"]): string {
  return [source.revision_number !== null ? `Revision ${source.revision_number}` : null, source.filename].filter(Boolean).join(" · ");
}

// --- Letters and contractor notifications -------------------------------------------------

// Letters are sent only as memoranda, from the Memoranda section; the first three categories
// are the manual letters sent before Stage 4, still shown to their contractor.
export type LetterCategory = "plan_change" | "project_concern" | "other" | "daily_memorandum" | "catch_up_plan";
export const LETTER_CATEGORY_LABELS: Record<LetterCategory, string> = {
  plan_change: "Construction plan change",
  project_concern: "Project concern",
  other: "Other",
  daily_memorandum: "Daily Memorandum",
  catch_up_plan: "Catch-up Plan Memorandum",
};

/** A memorandum's text keeps its layout (columns of the tables). */
export function isMemorandum(category: LetterCategory): boolean {
  return category === "daily_memorandum" || category === "catch_up_plan";
}

export type LetterParts = { title: string; fields: { label: string; value: string }[]; text: string };

/** A memorandum letter split for the contractor's reading view: the header's fields (Project,
 *  Location, To, From, Date, Subject) and the text. A letter without that early memorandum
 *  header, such as a formal letter (letterhead, address, salutation, signature), is all text. */
export function letterParts(body: string): LetterParts {
  const match = body.match(/^MEMORANDUM\n\n([\s\S]*?)\n-{10,}\n\n?([\s\S]*)$/);
  if (!match) return { title: "", fields: [], text: body };
  const fields = match[1]
    .split("\n")
    .map((line) => line.match(/^([A-Za-z]+):\s+(.*)$/))
    .filter((found): found is RegExpMatchArray => found !== null)
    .map((found) => ({ label: found[1], value: found[2] }));
  return { title: "MEMORANDUM", fields, text: match[2] };
}

export type NotificationLetter = {
  id: string;
  project_id: string;
  project_name: string;
  project_code: string;
  sender: string;
  category: LetterCategory;
  subject: string;
  body: string;
  revision_number: number | null;
  sent_at: string;
};

/** A change of the project's progress status, sent to its contractors by the backend. */
export type NotificationProgress = {
  project_id: string;
  project_name: string;
  project_code: string;
  status: "far_ahead" | "ahead" | "on_track" | "behind" | "critical";
  message: string;
};

/** A PERT-CPM revision a manager or site engineer confirmed as a significant plan change. */
export type NotificationPlanChange = {
  project_id: string;
  project_name: string;
  project_code: string;
  revision_id: string;
  revision_number: number;
  reviewed_by: string | null;
  message: string;
};

export type ContractorNotification = {
  id: string;
  kind: "letter" | "progress_status" | "plan_change";
  read: boolean;
  read_at: string | null;
  created_at: string;
  /** Set for a manager's letter. */
  letter: NotificationLetter | null;
  /** Set for a progress status notice. */
  progress: NotificationProgress | null;
  /** Set for a confirmed plan change. */
  plan_change: NotificationPlanChange | null;
};
export type ContractorNotifications = { unread_count: number; notifications: ContractorNotification[] };

export function parseNotifications(data: unknown): ContractorNotifications | null {
  const body = data as { notifications?: unknown } | null;
  if (!body || !Array.isArray(body.notifications)) return null;
  const notifications: ContractorNotification[] = [];
  for (const raw of body.notifications as Partial<ContractorNotification>[]) {
    if (typeof raw?.id !== "string") continue;
    const letter = typeof raw.letter?.subject === "string" ? raw.letter : null;
    const progress = !letter && typeof raw.progress?.message === "string" ? raw.progress : null;
    const planChange = !letter && !progress && typeof raw.plan_change?.message === "string" ? raw.plan_change : null;
    if (!letter && !progress && !planChange) continue;
    notifications.push({
      id: raw.id, read: raw.read === true, read_at: raw.read_at ?? null, created_at: raw.created_at ?? "",
      kind: letter ? "letter" : progress ? "progress_status" : "plan_change", letter, progress, plan_change: planChange,
    });
  }
  return { unread_count: notifications.filter((item) => !item.read).length, notifications };
}

/** The notice's heading, e.g. "Critically behind schedule". */
export const PROGRESS_NOTICE_TITLES: Record<NotificationProgress["status"], string> = {
  far_ahead: "Far ahead of schedule",
  ahead: "Ahead of schedule",
  on_track: "On track",
  behind: "Behind schedule",
  critical: "Critically behind schedule",
};

export function notificationReadUrl(notificationId: string): string {
  return `/api/notifications/${encodeURIComponent(notificationId)}/read`;
}

// --- PERT-CPM revisions ---------------------------------------------------------------------

export type RevisionStatus = "pending_review" | "confirmed_significant" | "not_significant";

export type PertCpmRevision = {
  id: string;
  revision_number: number;
  file_id: string;
  filename: string;
  content_type: string;
  size_bytes: number;
  change_summary: string | null;
  submitted_by: string;
  submitted_at: string;
  review_status: RevisionStatus;
  reviewed_by: string | null;
  reviewed_at: string | null;
  review_note: string | null;
};

export const REVISION_STATUS_LABELS: Record<RevisionStatus, string> = {
  pending_review: "Awaiting review",
  confirmed_significant: "Significant plan change confirmed",
  not_significant: "Not a significant change",
};

export function revisionsUrl(projectId: string): string {
  return `/api/projects/${encodeURIComponent(projectId)}/pert-cpm/revisions`;
}

export function revisionFileUrl(projectId: string, revisionId: string): string {
  return `${revisionsUrl(projectId)}/${encodeURIComponent(revisionId)}/file`;
}

export function revisionReviewUrl(projectId: string, revisionId: string): string {
  return `${revisionsUrl(projectId)}/${encodeURIComponent(revisionId)}/review`;
}

/** Who is offered each action; the backend checks again (a site engineer only as a member).
 *  A manager uploads revisions and may also confirm their own upload. */
export const canUploadRevision = (role: string) => role === "manager";
export const canReviewRevision = (role: string) => role === "manager" || role === "site_engineer";

export type ReviewForm = { decision: string; note: string };

/** A review is an explicit decision with a note; nothing is decided automatically. */
export function validateReview(form: ReviewForm): { ok: true; payload: { decision: "confirmed_significant" | "not_significant"; note: string } } | { ok: false; message: string } {
  if (form.decision !== "confirmed_significant" && form.decision !== "not_significant") return { ok: false, message: "Choose whether this revision is a significant plan change." };
  const note = form.note.trim();
  if (!note) return { ok: false, message: "Write a review note explaining your decision." };
  if (note.length > 2000) return { ok: false, message: "The review note can be at most 2000 characters." };
  return { ok: true, payload: { decision: form.decision, note } };
}

// --- General weather location ------------------------------------------------------------------

export type GeneralLocation = { name: string; latitude: number; longitude: number };
export const GENERAL_LOCATION_KEY = "general-weather-location";

/** The location saved in this browser, or null when there is none or it is not valid. */
export function parseGeneralLocation(raw: string | null): GeneralLocation | null {
  if (!raw) return null;
  try {
    const value = JSON.parse(raw) as Partial<GeneralLocation>;
    const { name, latitude, longitude } = value;
    if (typeof name !== "string" || !name.trim() || typeof latitude !== "number" || typeof longitude !== "number") return null;
    if (!Number.isFinite(latitude) || !Number.isFinite(longitude) || Math.abs(latitude) > 90 || Math.abs(longitude) > 180) return null;
    return { name: name.slice(0, 300), latitude, longitude };
  } catch {
    return null;
  }
}

export function generalWeatherUrl({ latitude, longitude }: { latitude: number; longitude: number }): string {
  return `/api/weather?${new URLSearchParams({ latitude: latitude.toFixed(4), longitude: longitude.toFixed(4) })}`;
}

export function generalGeocodeUrl(query: string): string {
  return `/api/geocode?${new URLSearchParams({ q: query })}`;
}
