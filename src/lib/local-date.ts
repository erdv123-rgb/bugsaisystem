// The projects' local date (Philippines, Asia/Manila), the same date the backend uses
// (rag_backend/services/local_time.py), whatever the server's own time zone is.
// No imports, so it is unit-tested directly.

export const PROJECT_TIME_ZONE = "Asia/Manila";

/** Today's date in Manila as YYYY-MM-DD. */
export function manilaToday(now: Date = new Date()): string {
  return now.toLocaleDateString("en-CA", { timeZone: PROJECT_TIME_ZONE });
}

/** The Manila date (YYYY-MM-DD) of a backend timestamp such as "2026-10-20T16:30:00Z", not its
 *  UTC date: 16:30 UTC is already the next day in Manila. A timestamp without a time zone is
 *  UTC (the backend stores UTC). Anything unreadable is returned unchanged. */
export function manilaDate(timestamp: string): string {
  const hasZone = /(Z|[+-]\d{2}:?\d{2})$/i.test(timestamp);
  const parsed = new Date(hasZone || !timestamp.includes("T") ? timestamp : `${timestamp}Z`);
  return Number.isNaN(parsed.getTime()) ? timestamp : manilaToday(parsed);
}

/** The Manila clock time (24-hour "HH:MM") of a backend timestamp; "" when unreadable. */
export function manilaTime(timestamp: string): string {
  const hasZone = /(Z|[+-]\d{2}:?\d{2})$/i.test(timestamp);
  const parsed = new Date(hasZone || !timestamp.includes("T") ? timestamp : `${timestamp}Z`);
  return Number.isNaN(parsed.getTime()) ? "" : parsed.toLocaleTimeString("en-GB", { timeZone: PROJECT_TIME_ZONE, hour: "2-digit", minute: "2-digit", hour12: false });
}
