// Server-side only: loads the main dashboard feeds and the project page's revisions, members
// and memoranda. Import this only from server components. The backend enforces every rule.
import { redirect } from "next/navigation";
import { proxyToBackend } from "./backend";
import { parseAlerts, parseNotifications } from "./dashboard-feeds";
import type { ContractorNotifications, ManagerAlert, PertCpmRevision } from "./dashboard-feeds";
import { parseMemoranda } from "./memoranda";
import type { Memorandum } from "./memoranda";
import type { ProjectMember } from "./project-assignment";

type Loaded<T> = { ok: true; data: T } | { ok: false; message: string };

async function load<T>(path: string, parse: (data: unknown) => T | null, failure: string): Promise<Loaded<T>> {
  const response = await proxyToBackend(path);
  if (response.status === 401) redirect("/");
  if (!response.ok) return { ok: false, message: failure };
  try {
    const data = parse(await response.json());
    return data === null ? { ok: false, message: failure } : { ok: true, data };
  } catch {
    return { ok: false, message: failure };
  }
}

const list = <T>(data: unknown): T[] | null => (Array.isArray(data) ? (data as T[]) : null);

/** Managers only (GET /api/v1/alerts). */
export function loadManagerAlerts(): Promise<Loaded<ManagerAlert[]>> {
  return load("/api/v1/alerts", parseAlerts, "Alerts could not be loaded. Please try again.");
}

/** Contractors only (GET /api/v1/notifications). */
export function loadContractorNotifications(): Promise<Loaded<ContractorNotifications>> {
  return load("/api/v1/notifications", parseNotifications, "Notifications could not be loaded. Please try again.");
}

export function loadProjectRevisions(projectId: string): Promise<Loaded<PertCpmRevision[]>> {
  return load(`/api/v1/projects/${projectId}/pert-cpm/revisions`, list<PertCpmRevision>, "PERT-CPM revisions could not be loaded.");
}

export function loadProjectMembers(projectId: string): Promise<Loaded<ProjectMember[]>> {
  return load(`/api/v1/projects/${projectId}/members`, list<ProjectMember>, "Project members could not be loaded.");
}

/** Managers and member site engineers (GET /api/v1/projects/{id}/memoranda). */
export function loadProjectMemoranda(projectId: string): Promise<Loaded<Memorandum[]>> {
  return load(`/api/v1/projects/${projectId}/memoranda`, parseMemoranda, "The memoranda could not be loaded.");
}
