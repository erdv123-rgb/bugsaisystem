// Deleting a project (managers only; the backend allows only PROJECT_DELETER_ROLES and deletes
// everything in one transaction). These helpers decide what the page offers and shows; the
// backend checks again. No imports at runtime, so they are unit-tested directly.

export type DeletionSummary = { project_id: string; project_code: string; project_name: string; counts: Record<string, number> };

/** Only managers are offered "Delete project" (the backend refuses everyone else). */
export const canDeleteProjects = (role: string) => role === "manager";

export function deletionSummaryUrl(projectId: string): string {
  return `/api/projects/${encodeURIComponent(projectId)}/deletion-summary`;
}
export function projectUrl(projectId: string): string {
  return `/api/projects/${encodeURIComponent(projectId)}`;
}

/** The manager's project list, with the code of the project just deleted. */
export function afterDeletionPath(projectCode: string): string {
  return `/dashboard/projects/assign?deleted=${encodeURIComponent(projectCode)}`;
}

/** Project codes as the backend accepts them (1-50 characters, trimmed, no control characters). */
const PROJECT_CODE = /^(?=\S)[^\u0000-\u001f\u007f]{1,50}(?<=\S)$/;

/** "Project PRJ-1 was deleted." for a valid ?deleted= value, otherwise null. */
export function deletedMessage(value: string | string[] | undefined): string | null {
  return typeof value === "string" && PROJECT_CODE.test(value) ? `Project ${value} was deleted.` : null;
}

export function parseDeletionSummary(raw: unknown): DeletionSummary | null {
  if (typeof raw !== "object" || raw === null) return null;
  const body = raw as Record<string, unknown>;
  if (typeof body.project_id !== "string" || typeof body.project_code !== "string" || typeof body.counts !== "object" || body.counts === null) return null;
  const counts = Object.fromEntries(Object.entries(body.counts as Record<string, unknown>).filter((entry): entry is [string, number] => typeof entry[1] === "number"));
  return { project_id: body.project_id, project_code: body.project_code, project_name: typeof body.project_name === "string" ? body.project_name : "", counts };
}

// The backend's counts, in the order shown, as [singular, plural].
const COUNT_LABELS: [string, string, string][] = [
  ["members", "member", "members"],
  ["documents", "PERT-CPM or logbook file", "PERT-CPM and logbook files"],
  ["PERT-CPM revisions", "PERT-CPM revision", "PERT-CPM revisions"],
  ["activities", "PERT-CPM activity", "PERT-CPM activities"],
  ["daily logbooks", "daily logbook", "daily logbooks"],
  ["logbook links", "logbook link (recorded progress)", "logbook links (recorded progress)"],
  ["logbook link history", "logbook link change", "logbook link changes"],
  ["logbook line matches", "automatic line match", "automatic line matches"],
  ["schedule periods", "schedule period", "schedule periods"],
  ["progress status", "stored progress status", "stored progress statuses"],
  ["alerts", "manager alert", "manager alerts"],
  ["letters", "letter", "letters"],
  ["notifications", "contractor notification", "contractor notifications"],
  ["memoranda", "memorandum (draft or sent)", "memoranda (drafts and sent)"],
  ["weekly reports", "Weekly Accomplishment Report", "Weekly Accomplishment Reports"],
  ["monthly reports", "Monthly Progress Report", "Monthly Progress Reports"],
  ["contract changes", "contract change", "contract changes"],
  ["SWA uploads", "uploaded SWA", "uploaded SWAs"],
];

/** "2 members", "3 PERT-CPM and logbook files", ... (every kind, also those with 0). */
export function deletionLines(counts: Record<string, number>): string[] {
  return COUNT_LABELS.map(([key, one, many]) => {
    const count = counts[key] ?? 0;
    return `${count} ${count === 1 ? one : many}`;
  });
}

/** The Delete button is enabled only when the exact project code is typed (case-sensitive). */
export function confirmsDeletion(typed: string, projectCode: string): boolean {
  return projectCode !== "" && typed.trim() === projectCode;
}
