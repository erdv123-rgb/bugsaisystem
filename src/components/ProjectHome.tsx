"use client";

import { useState } from "react";
import Link from "next/link";
import { logbooksPagePath } from "@/lib/daily-logbooks";
import { filterProjects, formatProjectDate, projectStatusLabel } from "@/lib/project-home";
import { PROGRESS_STATUS_LABELS, formatPercent, formatSigned, progressSummary } from "@/lib/progress";
import type { ProjectProgress } from "@/lib/progress";
import type { ProjectSummary } from "@/lib/types";
import "@/styles/dashboards/home.css";

type Props =
  /** The signed-in user's projects (GET /projects/me), or the reason they could not be loaded. */
  | {
      access: "projects";
      projects: ProjectSummary[];
      loadError?: string;
      /** Site engineers: a shortcut under each card to the project's Daily logbooks upload. */
      logbookUpload?: boolean;
      /** Contractors: each project's progress as of today, by project ID (from the backend). */
      progress?: Record<string, ProjectProgress | { error: string }>;
    }
  /** Pending users have no project access, so nothing is loaded for them. */
  | { access: "none" };

// Project-centered homepage shared by the site engineer, manager, contractor and pending
// pages: search, project count and project cards. Everything shown
// comes from the backend; nothing is filled in when data does not exist yet.
export default function ProjectHome(props: Props) {
  const [query, setQuery] = useState("");
  const projects = props.access === "projects" ? props.projects : [];
  const loadError = props.access === "projects" ? props.loadError : undefined;
  const logbookUpload = props.access === "projects" && props.logbookUpload === true;
  const progress = props.access === "projects" ? props.progress : undefined;
  const visible = filterProjects(projects, query);
  const canSearch = props.access === "projects" && !loadError && projects.length > 0;

  const asOf = progressDate(progress);

  return (
    <section className="project-home" aria-label="Projects">
      <div className="project-home-summary">
        <div>
          <h2>Projects</h2>
          {asOf && <p className="project-home-asof">Progress as of {formatProjectDate(asOf)}.</p>}
          <p className="project-home-total"><strong>{visible.length}</strong> <span>{visible.length === 1 ? "Total project" : "Total projects"}</span></p>
        </div>
        <div className="project-home-search">
          <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7" /><path d="m20 20-4-4" /></svg>
          <input type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search projects" aria-label="Search projects by name" disabled={!canSearch} />
        </div>
      </div>

      <div className="project-home-body">
        <div className="project-home-main">
          {props.access === "none" ? (
            <EmptyState title="No projects available." text="Your account is waiting for an administrator to assign your role. Projects appear here once you are assigned to one." />
          ) : loadError ? (
            <EmptyState title="Projects could not be loaded." text={loadError} />
          ) : projects.length === 0 ? (
            <EmptyState title="No projects available." text="You have not been assigned to a project yet." />
          ) : visible.length === 0 ? (
            <EmptyState title="No matching projects." text={`No project name contains “${query.trim()}”.`} />
          ) : (
            <ul className="project-grid">
              {visible.map((project) => (
                <li key={project.id} className="project-grid-item">
                  <ProjectCard project={project} progress={progress?.[project.id]} />
                  {/* Beside the card, not inside it: the card is already a link. */}
                  {logbookUpload && <Link href={logbooksPagePath(project.id)} className="project-card-action">Upload daily logbook</Link>}
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </section>
  );
}

/** The date the progress figures are as of (the same for every project: today), if any loaded. */
function progressDate(progress?: Record<string, ProjectProgress | { error: string }>): string | null {
  for (const value of Object.values(progress ?? {})) {
    if (!("error" in value) && value.available && value.as_of) return value.as_of;
  }
  return null;
}

// Opens the project page (PERT-CPM baseline, weather and location of the project).
// The status, planned and actual figures are the backend's; without them the card says so.
function ProjectCard({ project, progress }: { project: ProjectSummary; progress?: ProjectProgress | { error: string } }) {
  const summary = progress ? progressSummary(progress) : { text: "Progress not available yet", status: null };
  const figures = summary.status && progress && !("error" in progress) ? progress : null;
  const meta = [project.location, `${formatProjectDate(project.start_date)} – ${formatProjectDate(project.end_date)}`].filter(Boolean).join(" · ");
  return (
    <Link href={`/dashboard/projects/${project.id}`} className="project-card-link card-lift">
      <article className="project-card">
        <p className="project-card-code">
          <span>{project.project_code}</span>
          <span className="project-card-state">{projectStatusLabel(project.status)}</span>
        </p>
        <h3 className="card-lift-accent">{project.name}</h3>
        <p className="project-card-meta">{meta}</p>
        {figures && summary.status ? (
          <>
            <p className={`project-card-pill project-card-pill--${summary.status}`}>
              {PROGRESS_STATUS_LABELS[summary.status]}{figures.slippage !== null && ` · ${formatSigned(figures.slippage)}`}
            </p>
            <div className="project-card-bars" title={summary.text}>
              <ProgressBar label="Planned" value={figures.planned_percent} kind="planned" />
              <ProgressBar label="Actual" value={figures.actual_percent} kind="actual" />
            </div>
          </>
        ) : (
          <p className="project-card-progress">{summary.text}</p>
        )}
      </article>
    </Link>
  );
}

// One labelled bar; its width is the backend's percentage (0–100), the number is shown beside it.
function ProgressBar({ label, value, kind }: { label: string; value: number | null; kind: "planned" | "actual" }) {
  const width = value === null ? 0 : Math.min(100, Math.max(0, value));
  return (
    <div className={`project-card-bar project-card-bar--${kind}`}>
      <div className="project-card-bar-head">
        <span>{label}</span>
        <strong>{formatPercent(value)}</strong>
      </div>
      <div className="project-card-bar-track" aria-hidden="true">
        <span style={{ width: `${width}%` }} />
      </div>
    </div>
  );
}

function EmptyState({ title, text }: { title: string; text: string }) {
  return (
    <div className="project-home-empty" role="status">
      <p><strong>{title}</strong></p>
      <p>{text}</p>
    </div>
  );
}
