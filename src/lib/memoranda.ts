// DSS documents of a project (Stage 4): the Daily Memo (nine types) and the Catch-up Plan
// Memorandum (/api/v1/projects/{id}/memoranda), for the manager only. The backend generates them
// in the background from the project's verified data, checks every number silently, and returns
// the letter only (no facts, no fact IDs). No framework imports, so these helpers are unit-tested.

export type MemorandumKind = "daily_memorandum" | "catch_up_plan";
export type MemorandumStatus = "generating" | "failed" | "draft" | "sent";
export type MemoType =
  | "site_report" | "manpower" | "equipment" | "materials" | "safety" | "weather" | "site_instruction" | "quality" | "incident";
export type NotesRule = "required" | "optional" | "none";

export type Memorandum = {
  id: string;
  kind: MemorandumKind;
  title: string;
  memo_type: MemoType | null;
  notes: string | null;
  status: MemorandumStatus;
  error: string | null;
  memo_date: string | null;
  as_of: string | null;
  recipient_id: string | null;
  recipient_username: string | null;
  recipient_name: string | null;
  subject: string | null;
  header: string | null;
  /** The letter's body (without the head and the signature): what the manager edits. */
  body: string | null;
  /** The whole formal letter as the contractor receives it: as sent, or a draft's preview. */
  letter: string | null;
  model: string | null;
  created_by: string;
  created_at: string;
  generated_at: string | null;
  sent_by: string | null;
  sent_at: string | null;
  /** When the contractor opened the sent letter (null: not yet, or not sent). */
  read_at: string | null;
  can_edit: boolean;
};

/** The nine Daily Memo types, in the manager's list, with whether the manager types notes. */
export const MEMO_TYPES: { value: MemoType; label: string; notes: NotesRule }[] = [
  { value: "site_report", label: "Daily Site Report / Daily Accomplishment Report", notes: "none" },
  { value: "manpower", label: "Daily Manpower Report", notes: "none" },
  { value: "equipment", label: "Daily Equipment Report", notes: "none" },
  { value: "materials", label: "Daily Materials Report / Delivery Memo", notes: "required" },
  { value: "safety", label: "Daily Safety Report / Toolbox Meeting Memo", notes: "optional" },
  { value: "weather", label: "Daily Weather Report", notes: "none" },
  { value: "site_instruction", label: "Site Instruction Memo", notes: "none" },
  { value: "quality", label: "Daily Quality / Inspection Memo", notes: "required" },
  { value: "incident", label: "Incident / Non-Conformance Memo", notes: "optional" },
];
export const CATCH_UP_TITLE = "Catch-up Plan Memorandum";

export const STATUS_LABELS: Record<MemorandumStatus, string> = {
  generating: "Generating…",
  failed: "Not created",
  draft: "Draft",
  sent: "Sent",
};

/** The page asks again this often while a letter is being generated. */
export const POLL_INTERVAL_MS = 3000;
export const BODY_MAX = 18000;
export const NOTES_MAX = 2000;

/** Only the manager sees, generates, edits and sends memoranda; contractors read the letters
 *  sent to them in their notifications. The backend checks again. */
export function canViewMemoranda(role: string): boolean {
  return role === "manager";
}

export function canEditMemoranda(role: string): boolean {
  return role === "manager";
}

export function notesRule(memoType: string): NotesRule {
  return MEMO_TYPES.find((type) => type.value === memoType)?.notes ?? "none";
}

/** Why the notes cannot be used for this type, or null (the backend checks again). */
export function notesProblem(memoType: string, notes: string): string | null {
  const rule = notesRule(memoType);
  if (rule === "required" && !notes.trim()) return "Write the notes for this memo first.";
  if (rule !== "none" && notes.length > NOTES_MAX) return `The notes can be at most ${NOTES_MAX.toLocaleString("en-US")} characters.`;
  return null;
}

/** What Generate sends for a Daily Memo: notes only for the types that take them. */
export function dailyPayload(memoType: MemoType, memoDate: string, notes: string, recipientId: string) {
  return {
    kind: "daily_memorandum" as const,
    memo_type: memoType,
    memo_date: memoDate || null,
    notes: notesRule(memoType) === "none" ? null : notes.trim() || null,
    recipient_id: recipientId || null,
  };
}

export function memorandaUrl(projectId: string, documentId?: string, action?: "regenerate" | "send"): string {
  const base = `/api/projects/${encodeURIComponent(projectId)}/memoranda`;
  if (!documentId) return base;
  return `${base}/${encodeURIComponent(documentId)}${action ? `/${action}` : ""}`;
}

const KINDS = new Set<string>(["daily_memorandum", "catch_up_plan"]);
const STATUSES = new Set<string>(["generating", "failed", "draft", "sent"]);
const TYPES = new Set<string>(MEMO_TYPES.map((type) => type.value));
const text = (value: unknown): string | null => (typeof value === "string" ? value : null);

/** One document from the backend, or null when it is not what was expected. */
export function parseMemorandum(raw: unknown): Memorandum | null {
  const body = raw as Record<string, unknown> | null;
  if (!body || typeof body.id !== "string" || !KINDS.has(String(body.kind)) || !STATUSES.has(String(body.status))) return null;
  const kind = body.kind as MemorandumKind;
  const memoType = TYPES.has(String(body.memo_type)) ? (body.memo_type as MemoType) : null;
  return {
    id: body.id, kind, title: text(body.title) ?? memoTitle(kind, memoType), memo_type: memoType, notes: text(body.notes),
    status: body.status as MemorandumStatus, error: text(body.error), memo_date: text(body.memo_date), as_of: text(body.as_of),
    recipient_id: text(body.recipient_id), recipient_username: text(body.recipient_username), recipient_name: text(body.recipient_name),
    subject: text(body.subject), header: text(body.header), body: text(body.body), letter: text(body.letter),
    model: text(body.model), created_by: text(body.created_by) ?? "", created_at: text(body.created_at) ?? "",
    generated_at: text(body.generated_at), sent_by: text(body.sent_by), sent_at: text(body.sent_at), read_at: text(body.read_at),
    can_edit: body.can_edit === true,
  };
}

export function parseMemoranda(raw: unknown): Memorandum[] | null {
  if (!Array.isArray(raw)) return null;
  return raw.map(parseMemorandum).filter((item): item is Memorandum => item !== null);
}

export function memoTitle(kind: MemorandumKind, memoType: MemoType | null): string {
  if (kind === "catch_up_plan") return CATCH_UP_TITLE;
  return MEMO_TYPES.find((type) => type.value === memoType)?.label ?? "Daily Memo";
}

/** The drafts (and letters being generated or not created) and the sent history, newest sent first. */
export function splitMemoranda(items: Memorandum[]): { working: Memorandum[]; sent: Memorandum[] } {
  const sent = items.filter((item) => item.status === "sent").sort((a, b) => (b.sent_at ?? "").localeCompare(a.sent_at ?? ""));
  return { working: items.filter((item) => item.status !== "sent"), sent };
}

/** "Read" / "Unread" for a sent letter. */
export function readLabel(item: Memorandum): string {
  return item.read_at ? "Read" : "Unread";
}

/** Dates (YYYY-MM-DD) a Daily Memo can be generated for: the verified logbooks', newest first. */
export function memorandumDates(logbooks: { log_date: string; status: string }[]): string[] {
  return [...new Set(logbooks.filter((logbook) => logbook.status === "verified").map((logbook) => logbook.log_date))].sort().reverse();
}

type ProgressLike = {
  available: boolean;
  thresholds: { behind: number };
  activities: { late_critical: boolean; delay_days: number; slippage: number; work_days: number }[];
};

/** A Catch-up Plan is offered when some work is recorded and an activity is behind (the backend's rule). */
export function catchUpNeeded(progress: ProgressLike | { error: string }): boolean {
  if ("error" in progress || !progress.available) return false;
  if (!progress.activities.some((activity) => activity.work_days > 0)) return false;
  return progress.activities.some(
    (activity) => activity.late_critical || activity.delay_days > 0 || activity.slippage <= progress.thresholds.behind,
  );
}

/** Why the edited text cannot be saved, or null. */
export function bodyProblem(body: string): string | null {
  if (!body.trim()) return "The letter text cannot be empty.";
  if (body.length > BODY_MAX) return `The letter text can be at most ${BODY_MAX.toLocaleString("en-US")} characters.`;
  return null;
}

/** "Draft · Daily Manpower Report for 31 March 2026 · to Daniel Olofernes (olofernesdaniel)". */
export function memorandumSummary(item: Memorandum): string {
  const to = item.recipient_name ? `${item.recipient_name} (${item.recipient_username})` : item.recipient_username;
  return [STATUS_LABELS[item.status], item.subject ?? item.title, to ? `to ${to}` : "no recipient chosen"].join(" · ");
}
