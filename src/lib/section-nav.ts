// The project sidebar (components/ProjectSidebar.tsx). No framework imports, so it is unit-tested.
// Every item is ONE section of the project page, shown alone: /dashboard/projects/<id>?section=<id>
// (Overview: no ?section). Refresh, shared links and back/forward open that section; old
// #section links are sent to it (components/SectionHashRedirect.tsx). The project's other pages
// (logbooks, schedule, SWA, reports) mark the item they belong to.

export type PageSection = { id: string; label: string };
export type SectionGroup = { label: string | null; items: PageSection[] };

/** What the user's role may see (the same rules as the project page; the backend checks again). */
export type SectionVisibility = { swa: boolean; memoranda: boolean; reports: boolean; siteLogs: boolean };

/** The sidebar's groups for this user: the main items, DOCUMENTS and REPORTS (an empty group is left out). */
export function projectNavGroups(show: SectionVisibility): SectionGroup[] {
  const groups: SectionGroup[] = [
    {
      label: null,
      items: [
        { id: "overview", label: "Overview" },
        { id: "progress", label: "Progress" },
        { id: "weather", label: "Weather & map" },
        ...(show.siteLogs ? [{ id: "site-logs", label: "Site logs" }] : []),
      ],
    },
    {
      label: "Documents",
      items: [
        { id: "pert-cpm", label: "PERT-CPM" },
        ...(show.swa ? [{ id: "swa", label: "Monthly SWA" }] : []),
        { id: "revisions", label: "Revisions" },
      ],
    },
    {
      label: "Reports",
      items: [
        ...(show.memoranda ? [{ id: "memoranda", label: "Memoranda" }] : []),
        ...(show.reports ? [{ id: "reports", label: "Weekly & monthly" }] : []),
      ],
    },
  ];
  return groups.filter((group) => group.items.length > 0);
}

/** Old #section anchors that belong to a sidebar item without being one. */
export const SECTION_ALIASES: Record<string, string> = { "weather-notes": "weather" };

export const DEFAULT_SECTION = "overview";

/** The project page's path. */
export function projectPagePath(projectId: string): string {
  return `/dashboard/projects/${encodeURIComponent(projectId)}`;
}

/** The URL of one section of the project page (Overview is the page itself). */
export function projectSectionPath(projectId: string, section: string): string {
  const base = projectPagePath(projectId);
  return section === DEFAULT_SECTION ? base : `${base}?section=${encodeURIComponent(section)}`;
}

/** The section to show: the requested one when this user's sidebar has it, else Overview (also
 *  for a hidden section typed into the address bar). */
export function resolveSection(requested: unknown, groups: SectionGroup[]): string {
  const value = Array.isArray(requested) ? requested[0] : requested;
  if (typeof value !== "string") return DEFAULT_SECTION;
  const id = Object.hasOwn(SECTION_ALIASES, value) ? SECTION_ALIASES[value] : value;
  return groups.some((group) => group.items.some((item) => item.id === id)) ? id : DEFAULT_SECTION;
}

/** The label of a section (for the page's kicker). */
export function sectionLabel(section: string, groups: SectionGroup[]): string {
  for (const group of groups) for (const item of group.items) if (item.id === section) return item.label;
  return "Overview";
}

/**
 * The sidebar item of one of the project's other pages (null on the project page itself, where
 * the section being read is marked instead).
 */
export function sectionForPath(pathname: string | null, projectId: string): string | null {
  if (!pathname) return null;
  const base = projectPagePath(projectId);
  if (pathname === base || !pathname.startsWith(`${base}/`)) return null;
  const sub = pathname.slice(base.length + 1).split("/")[0];
  const owners: Record<string, string> = {
    logbooks: "site-logs",
    schedule: "pert-cpm",
    activities: "pert-cpm",
    swa: "swa",
    "weekly-reports": "reports",
    "monthly-reports": "reports",
  };
  return owners[sub] ?? null;
}
