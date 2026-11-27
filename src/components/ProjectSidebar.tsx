"use client";

import { useEffect, useState, useSyncExternalStore } from "react";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import BrandLogo from "./BrandLogo";
import DeleteProjectButton from "./DeleteProjectButton";
import { projectPagePath, projectSectionPath, resolveSection, sectionForPath } from "@/lib/section-nav";
import type { SectionGroup } from "@/lib/section-nav";
import "@/styles/sidebar.css";
import "@/styles/dashboards/project-sidebar.css";

// Same width as the shared sidebar (src/components/Header.tsx, src/styles/header.css).
const WIDE_QUERY = "(min-width: 1024px)";
function subscribeWide(onChange: () => void) {
  const query = window.matchMedia(WIDE_QUERY);
  query.addEventListener("change", onChange);
  return () => query.removeEventListener("change", onChange);
}
const isWide = () => window.matchMedia(WIDE_QUERY).matches;

// Line icons in the shared sidebar's style (24 x 24, stroke): decorative, the label is the link text.
const ICONS: Record<string, string> = {
  overview: "M3 11.5 12 4l9 7.5M5.5 9.5V20h13V9.5",
  progress: "M5 20V13M10 20V6M15 20v-9M20 20V9",
  weather: "M12 21s-6.5-6.2-6.5-11a6.5 6.5 0 0 1 13 0c0 4.8-6.5 11-6.5 11zM12 12.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5z",
  "site-logs": "M5 4h14v16H5zM9 4v16",
  "pert-cpm": "M5 7h14M5 12h9M5 17h11",
  swa: "M7 3h7l5 5v13H7zM14 3v5h5",
  revisions: "M20 12a8 8 0 1 1-2.34-5.66M20 4v4.5h-4.5",
  memoranda: "M4 5h16v11H9l-5 4z",
  reports: "M4 5h16v14H4zM4 10h16",
};

function SectionIcon({ id }: { id: string }) {
  const path = ICONS[id];
  if (!path) return null;
  return (
    <svg className="sb-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      <path d={path} />
    </svg>
  );
}

type Props = {
  projectId: string;
  projectCode: string;
  projectName: string;
  location: string;
  statusLabel: string;
  groups: SectionGroup[];
  canDelete: boolean;
  username: string;
};

// The project's own sidebar, which takes the place of the shared one on every project page (the
// shared one is hidden there by src/styles/header.css). Wide screens: always shown on the left; only
// the page beside it scrolls. Narrow screens: a drawer opened with the ☰ button of the top bar,
// over a dimmed page; a menu item, the dimmed page or Escape closes it.
// Each item opens ONE section of the project page (?section=<id>, Overview by default), marked in
// yellow; on the project's other pages (logbooks, schedule, SWA, reports) the item they belong to is
// marked. A new section starts at the top of the page.
export default function ProjectSidebar({ projectId, projectCode, projectName, location, statusLabel, groups, canDelete, username }: Props) {
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const wide = useSyncExternalStore(subscribeWide, isWide, () => true);
  const onProjectPage = pathname === projectPagePath(projectId);
  const section = onProjectPage ? resolveSection(searchParams.get("section"), groups) : null;
  const current = onProjectPage ? section : sectionForPath(pathname, projectId);
  const place = `${pathname}?${section ?? ""}`;

  // The drawer is open for the page and section it was opened on, so it closes after navigating.
  const [openOn, setOpenOn] = useState<string | null>(null);
  const open = !wide && openOn !== null && openOn === place;
  const close = () => setOpenOn(null);

  // Another section: start at the top of the page.
  useEffect(() => {
    if (section !== null) window.scrollTo({ top: 0 });
  }, [section]);

  // While the drawer is open: Escape closes it, and the page behind it does not scroll.
  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpenOn(null);
    };
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      document.body.style.overflow = overflow;
    };
  }, [open]);

  return (
    <>
      <div className="psb-topbar no-print">
        <button type="button" className="psb-menu sb-menu" aria-expanded={open} aria-controls="project-sidebar" aria-label={open ? "Close the project menu" : "Open the project menu"}
          onClick={() => setOpenOn(open ? null : place)}>
          <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d={open ? "M6 6l12 12M18 6 6 18" : "M4 7h16M4 12h16M4 17h16"} /></svg>
        </button>
        <p className="psb-topbar-title"><span>{projectCode}</span> {projectName}</p>
      </div>
      {open && <div className="psb-backdrop sb-backdrop no-print" onClick={close} aria-hidden="true" />}
      <aside id="project-sidebar" className={open ? "psb sb-panel is-open no-print" : "psb sb-panel no-print"} inert={!open && !wide} aria-label="Project navigation">
        <div className="sb-brand">
          <BrandLogo variant="tile" />
          <p className="sb-brand-name">BUGSAI</p>
        </div>
        <Link className="sb-back" href="/dashboard" onClick={close}>
          <svg viewBox="0 0 16 16" aria-hidden="true" focusable="false"><path d="M13 8H3M7.5 3.5 3 8l4.5 4.5" /></svg>
          All projects
        </Link>
        <div className="sb-card">
          <p className="sb-card-label">Project {projectCode}</p>
          <p className="sb-card-title">{projectName}</p>
          <p className="sb-card-meta">{location} · {statusLabel}</p>
        </div>
        <nav className="psb-nav" aria-label="Sections of this project">
          {groups.map((group) => (
            <div key={group.label ?? "main"}>
              {group.label && <p className="sb-group-label">{group.label}</p>}
              <ul className="sb-list">
                {group.items.map((item) => {
                  const active = current === item.id;
                  return (
                    <li key={item.id}>
                      <Link href={projectSectionPath(projectId, item.id)} className={active ? "sb-link is-active" : "sb-link"}
                        aria-current={active ? "page" : undefined} onClick={close}>
                        <SectionIcon id={item.id} />
                        {item.label}
                      </Link>
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
        </nav>
        <div className="sb-footer">
          <Link className="sb-account" href="/dashboard/profile" onClick={close}>
            <span className="sb-avatar" aria-hidden="true">{username.trim().charAt(0).toUpperCase() || "?"}</span>
            <span className="sb-account-text"><span>{username}</span><small>Profile</small></span>
          </Link>
          {/* A div: the button brings its <dialog>. The drawer stays open while it is used. */}
          {canDelete && <div><DeleteProjectButton projectId={projectId} projectCode={projectCode} projectName={projectName} label="Delete project…" className="sb-danger" /></div>}
        </div>
      </aside>
    </>
  );
}
