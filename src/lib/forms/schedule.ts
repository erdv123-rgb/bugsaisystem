// Schedule calculations for the PERT-CPM preview: calendar days, critical path (CPM)
// and monthly reporting periods. No imports, so the frontend tests can load it directly.

const DAY_MS = 24 * 60 * 60 * 1000;
const MONTHS = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];

/** "YYYY-MM-DD" -> UTC day number (avoids time-zone shifts). */
export function toDayNumber(isoDate: string): number {
  const [year, month, day] = isoDate.split("-").map(Number);
  return Math.round(Date.UTC(year, month - 1, day) / DAY_MS);
}

export function fromDayNumber(dayNumber: number): string {
  return new Date(dayNumber * DAY_MS).toISOString().slice(0, 10);
}

export function addDays(isoDate: string, days: number): string {
  return fromDayNumber(toDayNumber(isoDate) + days);
}

/** Calendar days from start to end, counting both days (the forms' "C.D."). */
export function calendarDaysInclusive(startIso: string, endIso: string): number {
  return toDayNumber(endIso) - toDayNumber(startIso) + 1;
}

/** "March 28, 2025" */
export function formatLongDate(isoDate: string): string {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(isoDate)) return "";
  const [year, month, day] = isoDate.split("-").map(Number);
  return `${MONTHS[month - 1]} ${day}, ${year}`;
}

// --- Critical path method -------------------------------------------------------------

export type ScheduleActivity = { id: string; duration: number; predecessors: string[] };

export type ActivityTiming = {
  es: number; // early start (days after the project start)
  ef: number; // early finish
  ls: number; // late start
  lf: number; // late finish
  totalFloat: number;
  critical: boolean;
};

export type CpmResult =
  | { ok: true; projectDuration: number; order: string[]; timings: Record<string, ActivityTiming> }
  | { ok: false; error: string };

/** Forward and backward pass over finish-to-start dependencies. */
export function computeCpm(activities: ScheduleActivity[]): CpmResult {
  const byId = new Map(activities.map((activity) => [activity.id, activity]));
  if (byId.size !== activities.length) return { ok: false, error: "Each activity needs a unique code." };

  for (const activity of activities) {
    if (!activity.id) return { ok: false, error: "Each activity needs a code." };
    if (!Number.isFinite(activity.duration) || activity.duration < 0) {
      return { ok: false, error: `Activity ${activity.id} needs a duration of 0 or more days.` };
    }
    for (const predecessor of activity.predecessors) {
      if (predecessor === activity.id) return { ok: false, error: `Activity ${activity.id} cannot depend on itself.` };
      if (!byId.has(predecessor)) {
        return { ok: false, error: `Activity ${activity.id} depends on an unknown activity "${predecessor}".` };
      }
    }
  }

  const successors = new Map<string, string[]>(activities.map((activity) => [activity.id, []]));
  const remaining = new Map<string, number>();
  for (const activity of activities) {
    const predecessors = new Set(activity.predecessors);
    remaining.set(activity.id, predecessors.size);
    for (const predecessor of predecessors) successors.get(predecessor)?.push(activity.id);
  }

  // Topological order (Kahn's algorithm); anything left over is part of a loop.
  const queue = activities.filter((activity) => remaining.get(activity.id) === 0).map((activity) => activity.id);
  const order: string[] = [];
  while (queue.length > 0) {
    const id = queue.shift() as string;
    order.push(id);
    for (const successor of successors.get(id) ?? []) {
      const left = (remaining.get(successor) ?? 0) - 1;
      remaining.set(successor, left);
      if (left === 0) queue.push(successor);
    }
  }
  if (order.length !== activities.length) {
    return { ok: false, error: "The dependencies form a loop. Remove the circular dependency." };
  }

  const es: Record<string, number> = {};
  const ef: Record<string, number> = {};
  for (const id of order) {
    const activity = byId.get(id) as ScheduleActivity;
    es[id] = Math.max(0, ...activity.predecessors.map((predecessor) => ef[predecessor]));
    ef[id] = es[id] + activity.duration;
  }
  const projectDuration = Math.max(0, ...order.map((id) => ef[id]));

  const ls: Record<string, number> = {};
  const lf: Record<string, number> = {};
  for (const id of [...order].reverse()) {
    const next = successors.get(id) ?? [];
    lf[id] = next.length > 0 ? Math.min(...next.map((successor) => ls[successor])) : projectDuration;
    ls[id] = lf[id] - (byId.get(id) as ScheduleActivity).duration;
  }

  const timings: Record<string, ActivityTiming> = {};
  for (const id of order) {
    const totalFloat = ls[id] - es[id];
    timings[id] = { es: es[id], ef: ef[id], ls: ls[id], lf: lf[id], totalFloat, critical: Math.abs(totalFloat) < 1e-9 };
  }
  return { ok: true, projectDuration, order, timings };
}

// --- Monthly periods --------------------------------------------------------------------

/** Days are offsets from the project start; startDay is included, endDay is not. */
export type SchedulePeriod = { label: string; startDay: number; endDay: number };

function monthEnd(dayNumber: number): number {
  const date = new Date(dayNumber * DAY_MS);
  return Math.round(Date.UTC(date.getUTCFullYear(), date.getUTCMonth() + 1, 0) / DAY_MS);
}

function periodLabel(firstDay: number, lastDay: number): string {
  const [y1, m1, d1] = fromDayNumber(firstDay).split("-").map(Number);
  const [y2, m2, d2] = fromDayNumber(lastDay).split("-").map(Number);
  if (y1 === y2 && m1 === m2) return `${MONTHS[m1 - 1]} ${d1} - ${d2}, ${y1}`;
  if (y1 === y2) return `${MONTHS[m1 - 1]} ${d1} - ${MONTHS[m2 - 1]} ${d2}, ${y1}`;
  return `${MONTHS[m1 - 1]} ${d1}, ${y1} - ${MONTHS[m2 - 1]} ${d2}, ${y2}`;
}

/**
 * Calendar-month periods from the start date. A first partial month shorter than
 * `mergeStubDays` is joined to the next month (the sample form shows "March 28 - April 30").
 */
export function buildMonthlyPeriods(startIso: string, durationDays: number, mergeStubDays = 15): SchedulePeriod[] {
  const start = toDayNumber(startIso);
  const finish = start + Math.max(durationDays, 1); // first day after the schedule
  const periods: SchedulePeriod[] = [];
  let cursor = start;
  while (cursor < finish) {
    let last = monthEnd(cursor);
    if (periods.length === 0 && last - cursor + 1 < mergeStubDays && last + 1 < finish) last = monthEnd(last + 1);
    const lastIncluded = Math.min(last, finish - 1);
    periods.push({ label: periodLabel(cursor, lastIncluded), startDay: cursor - start, endDay: lastIncluded + 1 - start });
    cursor = lastIncluded + 1;
  }
  return periods;
}

/** Share (0-1) of an activity's days that falls in each period. */
export function shareByPeriod(startDay: number, duration: number, periods: SchedulePeriod[]): number[] {
  if (duration <= 0) return periods.map((period) => (startDay >= period.startDay && startDay < period.endDay ? 1 : 0));
  const end = startDay + duration;
  return periods.map((period) => Math.max(0, Math.min(end, period.endDay) - Math.max(startDay, period.startDay)) / duration);
}
