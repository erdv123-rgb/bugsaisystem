// The project page's section bar (components/ProjectSectionNav.tsx). No framework imports, so it
// is unit-tested.

export type PageSection = { id: string; label: string };

/** The project page's sections the user can see, in page order (the section bar's jump links). */
export function projectSections(show: { swa: boolean; weatherNotes: boolean; memoranda: boolean; reports: boolean; siteLogs: boolean }): PageSection[] {
  return [
    { id: "overview", label: "Overview" },
    { id: "pert-cpm", label: "PERT-CPM" },
    { id: "progress", label: "Progress" },
    { id: "weather", label: "Weather & map" },
    ...(show.swa ? [{ id: "swa", label: "Monthly SWA" }] : []),
    ...(show.weatherNotes ? [{ id: "weather-notes", label: "Weather notes" }] : []),
    { id: "revisions", label: "Revisions" },
    ...(show.memoranda ? [{ id: "memoranda", label: "Memoranda" }] : []),
    ...(show.reports ? [{ id: "reports", label: "Reports" }] : []),
    ...(show.siteLogs ? [{ id: "site-logs", label: "Site logs" }] : []),
  ];
}
