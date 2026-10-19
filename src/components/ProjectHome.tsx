"use client";

import { useState } from "react";
import Link from "next/link";
import { logbooksPagePath } from "@/lib/daily-logbooks";
import { filterProjects, formatProjectDate, projectStatusLabel } from "@/lib/project-home";
import { progressSummary } from "@/lib/progress";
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
// pages: search, contractor companies, project count and project cards. Everything shown
// comes from the backend; nothing is filled in when data does not exist yet.
export default function ProjectHome(props: Props) {
  const [query, setQuery] = useState("");
  const projects = props.access === "projects" ? props.projects : [];
  const loadError = props.access === "projects" ? props.loadError : undefined;
  const logbookUpload = props.access === "projects" && props.logbookUpload === true;
  const progress = props.access === "projects" ? props.progress : undefined;
  const visible = filterProjects(projects, query);
  const canSearch = props.access === "projects" && !loadError && projects.length > 0;

  return (
    <section className="project-home" aria-label="Projects">
      <div className="project-home-search">
        <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7" /><path d="m20 20-4-4" /></svg>
        <input type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search projects" aria-label="Search projects by name" disabled={!canSearch} />
      </div>

      <div className="project-home-body">
        {/* Contractor companies: projects do not record a contractor company yet, so only "All". */}
        <aside className="project-home-companies" aria-label="Contractor companies">
          <h2>Contractors</h2>
          <ul>
            <li><button type="button" aria-pressed="true">All</button></li>
          </ul>
          <p>No contractor companies available yet.</p>
        </aside>

        <div className="project-home-main">
          <p className="project-home-total">Total Project: <strong>{visible.length}</strong></p>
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

// Opens the project page (PERT-CPM baseline, weather and location of the project).
function ProjectCard({ project, progress }: { project: ProjectSummary; progress?: ProjectProgress | { error: string } }) {
  const summary = progress ? progressSummary(progress) : { text: "Progress not available yet", status: null };
  return (
    <Link href={`/dashboard/projects/${project.id}`} className="project-card-link">
      <article className="project-card">
        <h3>{project.name}</h3>
        <dl>
          <div><dt>Code</dt><dd>{project.project_code}</dd></div>
          <div><dt>Status</dt><dd>{projectStatusLabel(project.status)}</dd></div>
          <div><dt>Start</dt><dd>{formatProjectDate(project.start_date)}</dd></div>
          <div><dt>End</dt><dd>{formatProjectDate(project.end_date)}</dd></div>
        </dl>
        <p className={`project-card-progress${summary.status ? ` project-card-progress--${summary.status}` : ""}`}>{summary.text}</p>
      </article>
    </Link>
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
