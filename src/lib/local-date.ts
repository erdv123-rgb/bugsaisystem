// The projects' local date (Philippines, Asia/Manila), the same date the backend uses
// (rag_backend/services/local_time.py), whatever the server's own time zone is.
// No imports, so it is unit-tested directly.

export const PROJECT_TIME_ZONE = "Asia/Manila";

/** Today's date in Manila as YYYY-MM-DD. */
export function manilaToday(now: Date = new Date()): string {
  return now.toLocaleDateString("en-CA", { timeZone: PROJECT_TIME_ZONE });
}
