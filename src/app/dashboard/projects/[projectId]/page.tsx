import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import DashboardShell from "@/components/DashboardShell";
import ProjectSectionNav from "@/components/ProjectSectionNav";
import PertCpmBaselineUpload from "@/components/PertCpmBaselineUpload";
import PertCpmProgress from "@/components/PertCpmProgress";
import PertCpmRevisions from "@/components/PertCpmRevisions";
import PertCpmViewer from "@/components/PertCpmViewer";
import ProjectLocation from "@/components/ProjectLocation";
import ProjectMemoranda from "@/components/ProjectMemoranda";
import ProjectMonthlyReports from "@/components/ProjectMonthlyReports";
import ProjectWeeklyReports from "@/components/ProjectWeeklyReports";
import DeleteProjectButton from "@/components/DeleteProjectButton";
import ProjectProgress from "@/components/ProjectProgress";
import ProjectSwaUploads from "@/components/ProjectSwaUploads";
import ProjectWeather from "@/components/ProjectWeather";
import WeatherNotes from "@/components/WeatherNotes";
import { projectSections } from "@/lib/section-nav";
import { getSignedInUser } from "@/lib/dashboard";
import { canOpenProjects } from "@/lib/roles";
import { canEditLogbooks, canViewLogbooks, logbooksPagePath } from "@/lib/daily-logbooks";
import { canReviewRevision, canUploadRevision } from "@/lib/dashboard-feeds";
import {
  loadMonthlyReportMonths,
  loadMonthlyReports,
  loadProjectMemoranda,
  loadProjectMembers,
  loadProjectRevisions,
  loadWeeklyReports,
  loadWeeklyReportWeeks,
} from "@/lib/feeds";
import { isUuid } from "@/lib/ids";
import { manilaToday } from "@/lib/local-date";
import { canUploadPertCpm } from "@/lib/pert-cpm-upload";
import { canEditActivities } from "@/lib/project-activities";
import { canDeleteProjects } from "@/lib/project-deletion";
import { projectCoordinates } from "@/lib/project-detail";
import { canEditProjectLocation } from "@/lib/project-location";
import { formatProjectDate, projectStatusLabel } from "@/lib/project-home";
import { loadProgressSheet, loadProjectDetail, loadProjectLogbooks, loadProjectProgress, loadProjectWeather } from "@/lib/projects";
import { canEditMemoranda, canViewMemoranda, catchUpNeeded, memorandumDates } from "@/lib/memoranda";
import { canGenerateMonthlyReports, canViewMonthlyReports } from "@/lib/monthly-reports";
import { canGenerateWeeklyReports, canViewWeeklyReports } from "@/lib/weekly-reports";
import { canUploadSwa, scheduleRange } from "@/lib/swa-uploads";
import "@/styles/dashboards/project-detail.css";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Project" };

// Project monitoring page: the PERT-CPM baseline as uploaded, with the 7-day forecast and the
// map of the PROJECT's stored location beside it (never the user's device location).
// Progress comes from the backend (verified logbooks vs. the PERT-CPM) and is shown as not
// available until that data exists; site logs likewise. The PERT-CPM progress sheet shows the
// baseline's activities in the official layout with the logbook-based actual progress. Managers
// upload the PERT-CPM and import its schedule; contractors only view (and see no daily logbooks).
// Access is decided by the backend.
export default async function ProjectPage({ params }: { params: Promise<{ projectId: string }> }) {
  const user = await getSignedInUser();
  if (!user) redirect("/");
  if (user.role === "pending") redirect("/dashboard/pending");
  if (!canOpenProjects(user.role)) redirect("/dashboard"); // the admin: accounts and security only

  const { projectId } = await params;
  if (!isUuid(projectId)) notFound();
  const project = await loadProjectDetail(projectId);
  if (project === "not-found") notFound();
  if ("error" in project) throw new Error(project.error);

  const coordinates = projectCoordinates(project);
  const [weather, sheet] = await Promise.all([loadProjectWeather(project.id, coordinates !== null), loadProgressSheet(project.id)]);
  const showLogbooks = canViewLogbooks(user.role);
  const today = manilaToday(); // the projects' local date, as the backend uses
  const showMemoranda = canViewMemoranda(user.role);
  const editMemoranda = canEditMemoranda(user.role); // the manager: needs the contractor members to send to
  const showWeeklyReports = canViewWeeklyReports(user.role);
  const generateWeeklyReports = canGenerateWeeklyReports(user.role);
  const showMonthlyReports = canViewMonthlyReports(user.role);
  const generateMonthlyReports = canGenerateMonthlyReports(user.role);
  const [revisions, members, logbooks, progress, memoranda, weeklyReports, reportWeeks, monthlyReports, reportMonths] = await Promise.all([
    loadProjectRevisions(project.id),
    editMemoranda ? loadProjectMembers(project.id) : null,
    showLogbooks ? loadProjectLogbooks(project.id) : null,
    loadProjectProgress(project.id, today),
    showMemoranda ? loadProjectMemoranda(project.id) : null,
    showWeeklyReports ? loadWeeklyReports(project.id) : null,
    generateWeeklyReports ? loadWeeklyReportWeeks(project.id) : null,
    showMonthlyReports ? loadMonthlyReports(project.id) : null,
    generateMonthlyReports ? loadMonthlyReportMonths(project.id) : null,
  ]);
  const revisionList = revisions.ok ? revisions.data : [];
  const verifiedLogbooks = logbooks?.ok ? logbooks.logbooks.filter((logbook) => logbook.status === "verified").length : 0;
  // The SWA's months follow the PERT-CPM's dates (else the project's).
  const swaRange = "error" in sheet ? null : scheduleRange(sheet.rows);
  const showWeatherNotes = weather.status === "ok" && weather.advisories !== null;
  // The section bar's jump links: only the sections this user sees (each section below has the id).
  const sections = projectSections({
    swa: canUploadSwa(user.role), weatherNotes: showWeatherNotes, memoranda: Boolean(showMemoranda && memoranda),
    reports: Boolean(weeklyReports || monthlyReports), siteLogs: Boolean(logbooks),
  });

  return (
    <DashboardShell className="dash-project" kicker="Project" title={project.name} intro={`${project.project_code} · ${project.location}`} username={user.username} role={user.role}>
      <div className="pd">
        <div className="pd-back-row">
          <Link className="pd-back" href="/dashboard">
            <svg aria-hidden="true" viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d="M13 8H3M7.5 3.5 3 8l4.5 4.5" /></svg>
            Back to Home
          </Link>
        </div>
        <ProjectSectionNav sections={sections} />
        <section id="overview" className="pd-card pd-info pd-anchor" aria-label="Project information">
          <dl>
            <div><dt>Project</dt><dd>{project.name}</dd></div>
            <div><dt>Code</dt><dd>{project.project_code}</dd></div>
            <div><dt>Location</dt><dd>{project.location}</dd></div>
            <div><dt>Status</dt><dd>{projectStatusLabel(project.status)}</dd></div>
            <div><dt>Start</dt><dd>{formatProjectDate(project.start_date)}</dd></div>
            <div><dt>End</dt><dd>{formatProjectDate(project.end_date)}</dd></div>
            <div><dt>Baseline</dt><dd>{project.pert_cpm ? "PERT-CPM uploaded" : "No PERT-CPM yet"}</dd></div>
          </dl>
          {canDeleteProjects(user.role) && (
            // A div, not a p: the button brings its <dialog>, whose block content may not sit in a <p>.
            <div className="pd-card-note"><DeleteProjectButton projectId={project.id} projectCode={project.project_code} projectName={project.name} /></div>
          )}
        </section>

        <div className="pd-grid">
          {/* Left column: the PERT-CPM baseline, with the Progress section below it (same width). */}
          <div className="pd-main-col">
            <section id="pert-cpm" className="pd-card pd-main pd-anchor" aria-label="PERT-CPM baseline">
              <h2>PERT-CPM baseline</h2>
              <PertCpmViewer projectId={project.id} baseline={project.pert_cpm}>
                {canUploadPertCpm(user.role) && <PertCpmBaselineUpload projectId={project.id} />}
              </PertCpmViewer>
            </section>

            {/* One Progress section (figures, the activities in the PERT-CPM layout, the curve). Planned vs. actual from the
                backend (verified logbooks vs. the PERT-CPM); nothing is computed here. */}
            <div id="progress" className="pd-anchor">
              <ProjectProgress progress={progress} projectId={project.id}>
                <PertCpmProgress projectId={project.id} sheet={sheet} canSetUp={canEditActivities(user.role) && project.pert_cpm !== null} />
              </ProjectProgress>
            </div>
          </div>
          <aside id="weather" className="pd-side pd-anchor">
            <ProjectWeather weather={weather} location={project.location} />
            <ProjectLocation projectId={project.id} name={project.name} location={project.location} coordinates={coordinates} canEdit={canEditProjectLocation(user.role)} />
          </aside>
        </div>

        {/* The manager's SWA (Excel): the official actual progress starts from it. */}
        {canUploadSwa(user.role) && <div id="swa" className="pd-anchor"><ProjectSwaUploads projectId={project.id} startDate={swaRange?.start ?? project.start_date} endDate={swaRange?.end ?? project.end_date} today={today} /></div>}

        {/* Full width, below the weather and location: the day-by-day weather notes. */}
        {showWeatherNotes && weather.status === "ok" && weather.advisories !== null && (
          <div id="weather-notes" className="pd-anchor">
            <WeatherNotes advisories={weather.advisories} activities={weather.activities_at_risk} hasSchedule={weather.has_schedule === true} />
          </div>
        )}

        <div id="revisions" className="pd-anchor">
          <PertCpmRevisions
            projectId={project.id}
            revisions={revisionList}
            hasBaseline={project.pert_cpm !== null}
            canUpload={canUploadRevision(user.role)}
            canReview={canReviewRevision(user.role)}
            error={revisions.ok ? undefined : revisions.message}
          />
        </div>

        {showMemoranda && memoranda && (
          <div id="memoranda" className="pd-anchor">
            <ProjectMemoranda
              projectId={project.id}
              initial={memoranda.ok ? memoranda.data : null}
              initialError={memoranda.ok ? undefined : memoranda.message}
              canEdit={editMemoranda}
              contractors={members?.ok ? members.data.filter((member) => member.role === "contractor") : []}
              dates={logbooks?.ok ? memorandumDates(logbooks.logbooks) : []}
              catchUpPossible={catchUpNeeded(progress)}
            />
          </div>
        )}

        {/* One card for both official reports: the weekly part, then the monthly part. */}
        {(weeklyReports || monthlyReports) && (
          <section id="reports" className="pd-card pd-memo pd-reports pd-anchor" aria-label="Weekly and Monthly Reports">
            <h2>Weekly and Monthly Reports</h2>
            {weeklyReports && (
              <ProjectWeeklyReports
                projectId={project.id}
                initial={weeklyReports.ok ? weeklyReports.data : null}
                initialError={weeklyReports.ok ? (reportWeeks && !reportWeeks.ok ? reportWeeks.message : undefined) : weeklyReports.message}
                canGenerate={generateWeeklyReports}
                weeks={reportWeeks?.ok ? reportWeeks.data : []}
              />
            )}
            {monthlyReports && (
              <ProjectMonthlyReports
                projectId={project.id}
                initial={monthlyReports.ok ? monthlyReports.data : null}
                initialError={monthlyReports.ok ? (reportMonths && !reportMonths.ok ? reportMonths.message : undefined) : monthlyReports.message}
                canGenerate={generateMonthlyReports}
                months={reportMonths?.ok ? reportMonths.data : []}
              />
            )}
          </section>
        )}

        {logbooks && (
          <section id="site-logs" className="pd-card pd-anchor" aria-label="Site logs">
            <h2>Site logs</h2>
            {!logbooks.ok ? (
              <p className="pd-card-empty">{logbooks.message}</p>
            ) : logbooks.logbooks.length === 0 ? (
              <p className="pd-card-empty">No site logs yet. Daily Log Book entries for this project will be listed here.</p>
            ) : (
              <p className="pd-card-empty">
                {logbooks.logbooks.length} daily {logbooks.logbooks.length === 1 ? "logbook" : "logbooks"}: {verifiedLogbooks} verified, {logbooks.logbooks.length - verifiedLogbooks} awaiting the site engineer&apos;s review. Latest: {formatProjectDate(logbooks.logbooks[0].log_date)}.
              </p>
            )}
            <p className="pd-card-note">
              <Link className="pd-link-button" href={logbooksPagePath(project.id)}>{canEditLogbooks(user.role) ? "Upload and review daily logbooks" : "Open the daily logbooks"}</Link>
            </p>
          </section>
        )}
      </div>
    </DashboardShell>
  );
}
