// The admin's Security panel (Stage 7): failed sign-ins, locked accounts, the audit log and the
// active sessions. Everything here is shown to the admin only; the backend refuses anyone else.
// No imports at runtime, so it is unit-tested.

export type AuditEntry = {
  id: string;
  created_at: string;
  actor: string | null;
  actor_role: string | null;
  ip_address: string | null;
  action: string;
  target_type: string | null;
  target_id: string | null;
  details: Record<string, unknown> | null;
};

export type AuditPage = { entries: AuditEntry[]; total: number; page: number; page_size: number; actions: string[] };
export type FailedLoginCount = { value: string | null; attempts: number; latest: string };
export type FailedLogins = { hours: number; recent: AuditEntry[]; by_account: FailedLoginCount[]; by_ip: FailedLoginCount[] };
export type LockedAccount = { username: string; role: string; locked_until: string; seconds_left: number };
export type ActiveSession = {
  id: string;
  username: string;
  created_at: string;
  last_seen_at: string;
  expires_at: string;
  ip_address: string | null;
  user_agent: string | null;
  current: boolean;
};
export type AuditFilters = { user: string; action: string; date_from: string; date_to: string; page: number };

export const AUDIT_PAGE_SIZE = 25;
const AUDIT_PARAMS = ["user", "action", "date_from", "date_to", "page", "page_size"] as const;

export const ACTION_LABELS: Record<string, string> = {
  login_success: "Signed in",
  login_failed: "Failed sign-in",
  account_locked: "Account locked",
  account_unlocked: "Account unlocked",
  logout: "Signed out",
  session_ended: "Session ended by admin",
  password_changed: "Password changed",
  profile_updated: "Profile updated",
  account_created: "Account created",
  account_deleted: "Account deleted",
  account_activated: "Account activated",
  account_deactivated: "Account deactivated",
  role_changed: "Role changed",
  project_created: "Project created",
  project_deleted: "Project deleted",
  members_changed: "Members changed",
  pert_cpm_uploaded: "PERT-CPM uploaded",
  pert_cpm_reimported: "PERT-CPM re-imported",
  pert_cpm_edited: "PERT-CPM edited",
  swa_uploaded: "SWA uploaded",
  swa_deleted: "SWA deleted",
  logbook_verified: "Logbook verified",
  line_match_approved: "Line match approved",
  line_match_changed: "Line match changed",
  line_match_rejected: "Line match rejected",
  memorandum_sent: "Memorandum sent",
  memorandum_deleted: "Memorandum deleted",
  weekly_report_generated: "Weekly report generated",
  weekly_report_deleted: "Weekly report deleted",
  monthly_report_generated: "Monthly report generated",
  monthly_report_deleted: "Monthly report deleted",
  contract_values_changed: "Contract values changed",
};

const REASONS: Record<string, string> = {
  wrong_password: "wrong password",
  unknown_account: "unknown account",
  no_password: "no password set",
  inactive: "deactivated account",
  locked: "while locked",
};

export function actionLabel(action: string): string {
  return ACTION_LABELS[action] ?? action.replace(/_/g, " ");
}

/** The audit query for the backend: only the known filters, non-empty, in a fixed order. */
export function auditQuery(params: URLSearchParams | AuditFilters): string {
  const read = (key: string) =>
    params instanceof URLSearchParams ? params.get(key) : String((params as Record<string, unknown>)[key] ?? "");
  const query = new URLSearchParams();
  for (const key of AUDIT_PARAMS) {
    const value = (read(key) ?? "").trim();
    if (value) query.set(key, value.slice(0, 320));
  }
  if (!(params instanceof URLSearchParams)) query.set("page_size", String(AUDIT_PAGE_SIZE));
  const text = query.toString();
  return text ? `?${text}` : "";
}

/** "Page 2 of 5 (113 entries)". */
export function pageSummary(page: number, pageSize: number, total: number): string {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  return `Page ${Math.min(page, pages)} of ${pages} (${total} ${total === 1 ? "entry" : "entries"})`;
}

export function hasNextPage(page: number, pageSize: number, total: number): boolean {
  return page * pageSize < total;
}

/** A backend timestamp as Manila date and time, "2026-11-03 14:05:09". */
export function manilaDateTime(timestamp: string): string {
  const hasZone = /(Z|[+-]\d{2}:?\d{2})$/i.test(timestamp);
  const parsed = new Date(hasZone ? timestamp : `${timestamp}Z`);
  if (Number.isNaN(parsed.getTime())) return timestamp;
  return parsed.toLocaleString("sv-SE", { timeZone: "Asia/Manila", hour12: false });
}

/** What the entry was done to, and its main details, in one line. */
export function entrySummary(entry: AuditEntry): string {
  const details = entry.details ?? {};
  const text = (key: string) => (typeof details[key] === "string" || typeof details[key] === "number" ? String(details[key]) : "");
  const parts: string[] = [];
  if (entry.action === "login_failed" && text("reason")) parts.push(REASONS[text("reason")] ?? text("reason"));
  if (entry.action === "role_changed" && text("from")) parts.push(`${entry.target_id}: ${text("from")} → ${text("to")}`);
  else if (entry.target_type === "user" && entry.target_id && entry.target_id !== entry.actor) parts.push(entry.target_id);
  if (entry.action === "session_ended" && text("username")) parts.push(`session of ${text("username")}`);
  if (text("project_code")) parts.push(text("project_code"));
  if (text("added")) parts.push(`added ${text("added")}`);
  if (text("removed")) parts.push(`removed ${text("removed")}`);
  if (text("recipient")) parts.push(`to ${text("recipient")}`);
  if (text("filename")) parts.push(text("filename"));
  if (text("war_no")) parts.push(`WAR ${text("war_no")}`);
  if (text("mpr_no")) parts.push(`MPR ${text("mpr_no")}`);
  if (text("line")) parts.push(`line ${text("line")}`);
  if (text("method") && text("method") !== "password") parts.push(`via ${text("method").replace(/_/g, " ")}`);
  if (text("source") === "cli") parts.push("command line");
  return parts.join(" · ");
}

/** "Chrome on Windows"-style short name of a User-Agent; the raw text when not recognized. */
export function browserName(userAgent: string | null): string {
  if (!userAgent) return "—";
  const browser = /Edg\//.test(userAgent) ? "Edge" : /Firefox\//.test(userAgent) ? "Firefox" : /Chrome\//.test(userAgent) ? "Chrome" : /Safari\//.test(userAgent) ? "Safari" : null;
  const system = /Windows/.test(userAgent) ? "Windows" : /Android/.test(userAgent) ? "Android" : /iPhone|iPad/.test(userAgent) ? "iOS" : /Mac OS X/.test(userAgent) ? "macOS" : /Linux/.test(userAgent) ? "Linux" : null;
  if (browser && system) return `${browser} on ${system}`;
  return browser ?? userAgent.slice(0, 60);
}

export function secondsLeftText(seconds: number): string {
  return `${seconds} second${seconds === 1 ? "" : "s"}`;
}
