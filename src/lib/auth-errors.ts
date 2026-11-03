// Sign-in error codes passed back to the page as /?auth_error=<code>.
// Only codes from this list are shown; anything else becomes a generic message, so no
// text from the URL is ever displayed to the user.

export const AUTH_ERROR_MESSAGES = {
  google_cancelled: "Google sign-in was cancelled.",
  invalid_state: "Your sign-in attempt expired or was not valid. Please try again.",
  google_failed: "Google sign-in failed. Please try again.",
  google_unavailable: "Google could not be reached. Please try again later.",
  email_unavailable: "Your Google account must have a verified email address to sign in.",
  account_conflict: "This email address is already linked to a different Google account. Please contact the administrator.",
  account_inactive: "Your account has been deactivated. Please contact the administrator.",
  google_not_configured: "Google sign-in is not set up yet. Please contact the administrator.",
  account_locked: "Account temporarily locked after too many wrong passwords. Try again in a moment.",
  too_many_attempts: "Too many sign-in attempts from your network. Try again in a minute.",
} as const;

export type AuthErrorCode = keyof typeof AUTH_ERROR_MESSAGES;

export function normalizeAuthErrorCode(value: unknown): AuthErrorCode {
  return typeof value === "string" && Object.hasOwn(AUTH_ERROR_MESSAGES, value) ? (value as AuthErrorCode) : "google_failed";
}

export function authErrorMessage(value: unknown): string {
  return AUTH_ERROR_MESSAGES[normalizeAuthErrorCode(value)];
}
