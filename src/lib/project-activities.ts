// PERT-CPM activities (GET /api/v1/projects/{id}/activities). A manager imports them from the
// item table of the contractor's PERT-CPM Excel/CSV file on Schedule setup; they cannot be typed
// in or edited. Everyone who can open the project views them. Type-only imports, so they are
// unit-tested.

/** Only managers are offered Schedule setup; everyone else who can open the project views the
 *  activities (the backend checks again, PROJECT_ACTIVITY_EDITOR_ROLES). */
export const canEditActivities = (role: string) => role === "manager";

export type WorkSetting = "outdoor" | "indoor" | "mixed";

/** How the saved schedule got its planned dates ("manual": typed in before the import existed). */
export type ScheduleSource = "manual" | "import_cpm" | "import_dates" | "import_bars";

export type SavedActivity = {
  code: string;
  item_no: string | null;
  work_group: string | null;
  description: string;
  duration_days: number;
  predecessors: string[];
  unit: string | null;
  quantity: number | null;
  unit_cost: number | null;
  amount: number | null;
  work_setting: WorkSetting | null;
  planned_start: string;
  planned_finish: string;
  /** null: the schedule has no dependencies, so float is not available. */
  total_float: number | null;
  is_critical: boolean;
};

export type ActivitySummary = {
  activity_count: number;
  project_duration_days: number;
  planned_start: string | null;
  planned_finish: string | null;
  project_end_date: string;
  exceeds_end_date: boolean;
  days_beyond_end: number;
  /** null: not available (the schedule has no dependencies). */
  critical_path: string[] | null;
  total_amount: number | null;
  activities_with_cost: number;
};

export type ProjectActivities = {
  project_id: string;
  source: ScheduleSource | null;
  has_pert_cpm_file: boolean;
  entered_by: string | null;
  saved_at: string | null;
  activities: SavedActivity[];
  summary: ActivitySummary | null;
};

export const WORK_SETTING_LABELS: Record<WorkSetting, string> = { outdoor: "Outdoor", indoor: "Indoor", mixed: "Mixed" };

/** Where the planned dates came from, as shown with the schedule. */
export const SCHEDULE_SOURCE_LABELS: Record<ScheduleSource, string> = {
  manual: "Typed in from the contractor's PERT-CPM before the import existed; planned dates calculated with CPM from the project start date.",
  import_cpm: "Imported from the PERT-CPM file; planned dates calculated with CPM from its predecessors and No. of Days, from the project start date.",
  import_dates: "Imported from the PERT-CPM file; planned dates from its Start and Finish columns.",
  import_bars: "Imported from the PERT-CPM file; planned dates from its bar chart.",
};

export const CRITICAL_PATH_NOT_AVAILABLE = "Not available (the file has no dependencies)";

export function activitiesUrl(projectId: string): string {
  return `/api/projects/${encodeURIComponent(projectId)}/activities`;
}

/** The manager's Schedule setup page (the import). */
export function scheduleSetupUrl(projectId: string): string {
  return `/dashboard/projects/${encodeURIComponent(projectId)}/schedule`;
}

export function formatAmount(value: number): string {
  return value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

/** An activity's float: "Critical", "3 days", or "n/a" without dependencies. */
export function floatLabel(activity: Pick<SavedActivity, "is_critical" | "total_float">): string {
  if (activity.total_float === null) return "n/a";
  return activity.is_critical ? "Critical" : `${activity.total_float} days`;
}

const SOURCES: ScheduleSource[] = ["manual", "import_cpm", "import_dates", "import_bars"];

/** The saved list as returned by the backend, or null when the answer is not what was expected. */
export function parseProjectActivities(data: unknown): ProjectActivities | null {
  const body = data as Partial<ProjectActivities> | null;
  if (!body || typeof body.project_id !== "string" || !Array.isArray(body.activities)) return null;
  return {
    project_id: body.project_id,
    source: SOURCES.includes(body.source as ScheduleSource) ? (body.source as ScheduleSource) : null,
    has_pert_cpm_file: body.has_pert_cpm_file === true,
    entered_by: typeof body.entered_by === "string" ? body.entered_by : null,
    saved_at: typeof body.saved_at === "string" ? body.saved_at : null,
    activities: body.activities
      .filter((activity) => typeof activity?.code === "string" && typeof activity.planned_start === "string")
      .map((activity) => ({ ...activity, total_float: typeof activity.total_float === "number" ? activity.total_float : null })),
    summary: body.summary ? { ...body.summary, critical_path: Array.isArray(body.summary.critical_path) ? body.summary.critical_path : null } : null,
  };
}
