// The signed-in user's profile page (src/app/dashboard/profile, components/ProfileView.tsx).
// No imports, so it is unit-tested directly. The backend decides everything
// (GET/PATCH /api/v1/auth/profile, POST /api/v1/auth/change-password).

export type Profile = {
  username: string;
  name: string | null;
  email: string | null;
  role: string;
  has_password: boolean;
  google_linked: boolean;
  created_at: string | null;
  last_login_at: string | null;
};

// Same rules as the backend (rag_backend/services/auth_service.py, api/schemas.py).
export const MIN_PASSWORD_LENGTH = 10;
export const MAX_PASSWORD_LENGTH = 256;
export const DISPLAY_NAME_MAX_LENGTH = 100;

export const PROFILE_PATH = "/dashboard/profile";
export const PROFILE_URL = "/api/auth/profile";
export const CHANGE_PASSWORD_URL = "/api/auth/change-password";

const text = (value: unknown) => (typeof value === "string" ? value : null);

/** The backend's profile, or null when it cannot be read. */
export function parseProfile(data: unknown): Profile | null {
  if (!data || typeof data !== "object") return null;
  const raw = data as Record<string, unknown>;
  if (typeof raw.username !== "string" || typeof raw.role !== "string") return null;
  return {
    username: raw.username,
    name: text(raw.name),
    email: text(raw.email),
    role: raw.role,
    has_password: raw.has_password === true,
    google_linked: raw.google_linked === true,
    created_at: text(raw.created_at),
    last_login_at: text(raw.last_login_at),
  };
}

/** Up to two initials for the avatar: of the name ("Erica Del Carmen" -> "ED"), else of the username. */
export function initialsOf(name: string | null, username: string): string {
  const words = (name ?? "").trim().split(/\s+/).filter(Boolean);
  if (words.length >= 2) return (words[0][0] + words[1][0]).toUpperCase();
  if (words.length === 1) return words[0].slice(0, 2).toUpperCase();
  return username.trim().slice(0, 2).toUpperCase() || "?";
}

/** How the user signs in. */
export function signInMethod(profile: Pick<Profile, "has_password" | "google_linked">): string {
  if (profile.google_linked && profile.has_password) return "Google and password";
  if (profile.google_linked) return "Google";
  return "Password";
}

// Times are shown in Manila, like the rest of the system (lib/local-date.ts).
const TIME_ZONE = "Asia/Manila";

/** A backend timestamp (UTC when it has no zone), or null when unreadable. */
function readMoment(timestamp: string | null): Date | null {
  if (!timestamp) return null;
  const hasZone = /(Z|[+-]\d{2}:?\d{2})$/i.test(timestamp);
  const parsed = new Date(hasZone || !timestamp.includes("T") ? timestamp : `${timestamp}Z`);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

/** "Nov 27, 2026", or "" when unreadable. */
export function formatDay(timestamp: string | null): string {
  const moment = readMoment(timestamp);
  return moment ? moment.toLocaleDateString("en-US", { timeZone: TIME_ZONE, month: "short", day: "numeric", year: "numeric" }) : "";
}

/** "Nov 27, 2026, 14:05" (24-hour), or "" when unreadable. */
export function formatMoment(timestamp: string | null): string {
  const moment = readMoment(timestamp);
  if (!moment) return "";
  const time = moment.toLocaleTimeString("en-GB", { timeZone: TIME_ZONE, hour: "2-digit", minute: "2-digit", hour12: false });
  return `${formatDay(timestamp)}, ${time}`;
}

/** Checked in the browser before sending (the backend checks again): "" when fine. */
export function passwordChangeProblem(current: string, next: string, confirmation: string): string {
  if (!current) return "Enter your current password.";
  if (next.length < MIN_PASSWORD_LENGTH) return `The new password must be at least ${MIN_PASSWORD_LENGTH} characters.`;
  if (next.length > MAX_PASSWORD_LENGTH) return `The new password can be at most ${MAX_PASSWORD_LENGTH} characters.`;
  if (next !== confirmation) return "The new passwords do not match.";
  if (next === current) return "The new password must be different from the current one.";
  return "";
}

/** The name as it will be saved (trimmed, inner spaces collapsed), or a problem. */
export function cleanDisplayName(value: string): { ok: true; name: string } | { ok: false; message: string } {
  const name = value.split(/\s+/).filter(Boolean).join(" ");
  if (!name) return { ok: false, message: "Enter your name." };
  if (name.length > DISPLAY_NAME_MAX_LENGTH) return { ok: false, message: `Names can be at most ${DISPLAY_NAME_MAX_LENGTH} characters.` };
  return { ok: true, name };
}
