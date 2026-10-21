// Main dashboard feeds and the PERT-CPM revision workflow: types, labels, URLs and form
// rules (type-only imports, so they are unit-tested). The backend decides who may see
// what: alerts are for managers only, notifications for contractors only.

// --- Manager alerts ---------------------------------------------------------------------

export type AlertKind = "pert_cpm_uploaded" | "plan_change_confirmed";

export type ManagerAlert = {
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
};

export const ALERT_KIND_LABELS: Record<AlertKind, string> = {
  pert_cpm_uploaded: "New PERT-CPM file",
  plan_change_confirmed: "Confirmed plan change",
};

export function parseAlerts(data: unknown): ManagerAlert[] | null {
  if (!Array.isArray(data)) return null;
  return data.filter(
    (item): item is ManagerAlert =>
      typeof item?.id === "string" && (item.kind === "pert_cpm_uploaded" || item.kind === "plan_change_confirmed") && typeof item.project_id === "string" && typeof item.event_date === "string",
  );
}

/** "Revision 2 · plan.pdf", "plan.pdf", or "" when the source is unknown. */
export function alertSourceLabel(source: ManagerAlert["source"]): string {
  return [source.revision_number !== null ? `Revision ${source.revision_number}` : null, source.filename].filter(Boolean).join(" · ");
}

// --- Letters and contractor notifications -------------------------------------------------

export type LetterCategory = "plan_change" | "project_concern" | "other";
export const LETTER_CATEGORIES: LetterCategory[] = ["plan_change", "project_concern", "other"];
export const LETTER_CATEGORY_LABELS: Record<LetterCategory, string> = {
  plan_change: "Construction plan change",
  project_concern: "Project concern",
  other: "Other",
};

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

export type ProjectLetter = {
  id: string;
  project_id: string;
  sender: string;
  /** null once the recipient's account was deleted (the letter keeps their username). */
  recipient_id: string | null;
  recipient_username: string;
  recipient_name: string | null;
  recipient_deleted?: boolean;
  category: LetterCategory;
  subject: string;
  body: string;
  revision_number: number | null;
  sent_at: string;
  read_at: string | null;
};

export type LetterForm = { recipient_id: string; category: string; subject: string; body: string; revision_id: string };
export const EMPTY_LETTER: LetterForm = { recipient_id: "", category: "plan_change", subject: "", body: "", revision_id: "" };
export type LetterPayload = { recipient_id: string; category: LetterCategory; subject: string; body: string; revision_id: string | null };

export function validateLetter(form: LetterForm): { ok: true; payload: LetterPayload } | { ok: false; message: string } {
  if (!form.recipient_id) return { ok: false, message: "Choose the contractor who receives the letter." };
  if (!LETTER_CATEGORIES.includes(form.category as LetterCategory)) return { ok: false, message: "Choose what the letter is about." };
  const subject = form.subject.trim();
  const body = form.body.trim();
  if (!subject) return { ok: false, message: "Enter the letter's subject." };
  if (subject.length > 200) return { ok: false, message: "The subject can be at most 200 characters." };
  if (!body) return { ok: false, message: "Write the letter." };
  if (body.length > 5000) return { ok: false, message: "The letter can be at most 5000 characters." };
  return { ok: true, payload: { recipient_id: form.recipient_id, category: form.category as LetterCategory, subject, body, revision_id: form.revision_id || null } };
}

export function projectLettersUrl(projectId: string): string {
  return `/api/projects/${encodeURIComponent(projectId)}/letters`;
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
export const canSendLetters = (role: string) => role === "manager";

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
