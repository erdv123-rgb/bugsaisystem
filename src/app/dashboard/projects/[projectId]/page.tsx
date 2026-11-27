import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import DashboardShell from "@/components/DashboardShell";
import SectionHashRedirect from "@/components/SectionHashRedirect";
import PertCpmBaselineUpload from "@/components/PertCpmBaselineUpload";
import PertCpmProgress from "@/components/PertCpmProgress";
import PertCpmRevisions from "@/components/PertCpmRevisions";
import PertCpmViewer from "@/components/PertCpmViewer";
import ProjectLocation from "@/components/ProjectLocation";
import ProjectMemoranda from "@/components/ProjectMemoranda";
import ProjectMonthlyReports from "@/components/ProjectMonthlyReports";
import ProjectWeeklyReports from "@/components/ProjectWeeklyReports";
import ProjectProgress from "@/components/ProjectProgress";
import ProjectSwaUploads from "@/components/ProjectSwaUploads";
import ProjectWeather from "@/components/ProjectWeather";
import WeatherNotes from "@/components/WeatherNotes";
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
import { projectCoordinates } from "@/lib/project-detail";
import type { ProjectDetail } from "@/lib/project-detail";
import { canEditProjectLocation } from "@/lib/project-location";
import { formatProjectDate, projectStatusLabel } from "@/lib/project-home";
import { loadProgressSheet, loadProjectDetail, loadProjectLogbooks, loadProjectProgress, loadProjectWeather } from "@/lib/projects";
import { canEditMemoranda, catchUpNeeded, memorandumDates } from "@/lib/memoranda";
import { canGenerateMonthlyReports, canViewMonthlyReports } from "@/lib/monthly-reports";
import { canGenerateWeeklyReports, canViewWeeklyReports } from "@/lib/weekly-reports";
import { projectGroupsFor } from "@/lib/project-sections";
import { resolveSection, sectionLabel } from "@/lib/section-nav";
import { scheduleRange } from "@/lib/swa-uploads";
import "@/styles/dashboards/project-detail.css";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Project" };

type Props = { params: Promise<{ projectId: string }>; searchParams: Promise<{ section?: string | string[] }> };

// Project monitoring page. It shows ONE section at a time, chosen in the project sidebar
// (./layout.tsx, components/ProjectSidebar.tsx): /dashboard/projects/<id>?section=<id>, Overview by
// default. Only the shown section's data is loaded. A section this role does not see (also when
// typed into the address bar) shows Overview instead; the backend checks access again.
// The forecast and map use the PROJECT's stored location (never the user's device location).
// Progress comes from the backend (verified logbooks vs. the PERT-CPM). Managers upload the
// PERT-CPM and import its schedule; contractors only view (and see no daily logbooks).
export default async function ProjectPage({ params, searchParams }: Props) {
  const user = await getSignedInUser();
  if (!user) redirect("/");
  if (user.role === "pending") redirect("/dashboard/pending");
  if (!canOpenProjects(user.role)) redirect("/dashboard"); // the admin: accounts and security only

  const { projectId } = await params;
  if (!isUuid(projectId)) notFound();
  const project = await loadProjectDetail(projectId);
  if (project === "not-found") notFound();
  if ("error" in project) throw new Error(project.error);

  const groups = projectGroupsFor(user.role);
  const section = resolveSection((await searchParams).section, groups);
  const today = manilaToday(); // the projects' local date, as the backend uses

  return (
    <DashboardShell className="dash-project" kicker={section === "overview" ? "Project" : sectionLabel(section, groups)} title={project.name}
      intro={`${project.project_code} · ${project.location}`} username={user.username} role={user.role}>
      {/* Old links to #sections open that section. */}
      <SectionHashRedirect projectId={project.id} />
      <div className="pd" data-section={section}>
        {section === "overview" && <OverviewSection project={project} />}
        {section === "progress" && <ProgressSection project={project} role={user.role} today={today} />}
        {section === "weather" && <WeatherSection project={project} role={user.role} />}
        {section === "site-logs" && <SiteLogsSection projectId={project.id} role={user.role} />}
        {section === "pert-cpm" && (
          <section id="pert-cpm" className="pd-card pd-main pd-anchor" aria-label="PERT-CPM baseline">
            <h2>PERT-CPM baseline</h2>
            <PertCpmViewer projectId={project.id} baseline={project.pert_cpm}>
              {canUploadPertCpm(user.role) && <PertCpmBaselineUpload projectId={project.id} />}
            </PertCpmViewer>
          </section>
        )}
        {section === "swa" && <SwaSection project={project} today={today} />}
        {section === "revisions" && <RevisionsSection project={project} role={user.role} />}
        {section === "memoranda" && <MemorandaSection projectId={project.id} role={user.role} today={today} />}
        {section === "reports" && <ReportsSection projectId={project.id} role={user.role} />}
      </div>
    </DashboardShell>
  );
}

type Project = ProjectDetail;

function OverviewSection({ project }: { project: Project }) {
  return (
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
    </section>
  );
}

// Figures, the activities in the PERT-CPM layout and the curve. Planned vs. actual from the
// backend (verified logbooks vs. the PERT-CPM); nothing is computed here.
async function ProgressSection({ project, role, today }: { project: Project; role: string; today: string }) {
  const [progress, sheet] = await Promise.all([loadProjectProgress(project.id, today), loadProgressSheet(project.id)]);
  return (
    <div id="progress" className="pd-anchor">
      <ProjectProgress progress={progress} projectId={project.id}>
        <PertCpmProgress projectId={project.id} sheet={sheet} canSetUp={canEditActivities(role) && project.pert_cpm !== null} />
      </ProjectProgress>
    </div>
  );
}

// The 7-day forecast and the map of the project's stored location, then the day-by-day notes.
async function WeatherSection({ project, role }: { project: Project; role: string }) {
  const coordinates = projectCoordinates(project);
  const weather = await loadProjectWeather(project.id, coordinates !== null);
  return (
    <>
      <div id="weather" className="pd-weather-grid pd-anchor">
        <ProjectWeather weather={weather} location={project.location} />
        <ProjectLocation projectId={project.id} name={project.name} location={project.location} coordinates={coordinates} canEdit={canEditProjectLocation(role)} />
      </div>
      {weather.status === "ok" && weather.advisories !== null && (
        <div id="weather-notes" className="pd-anchor">
          <WeatherNotes advisories={weather.advisories} activities={weather.activities_at_risk} hasSchedule={weather.has_schedule === true} />
        </div>
      )}
    </>
  );
}

async function SiteLogsSection({ projectId, role }: { projectId: string; role: string }) {
  const logbooks = await loadProjectLogbooks(projectId);
  const verified = logbooks.ok ? logbooks.logbooks.filter((logbook) => logbook.status === "verified").length : 0;
  return (
    <section id="site-logs" className="pd-card pd-anchor" aria-label="Site logs">
      <h2>Site logs</h2>
      {!logbooks.ok ? (
        <p className="pd-card-empty">{logbooks.message}</p>
      ) : logbooks.logbooks.length === 0 ? (
        <p className="pd-card-empty">No site logs yet. Daily Log Book entries for this project will be listed here.</p>
      ) : (
        <p className="pd-card-empty">
          {logbooks.logbooks.length} daily {logbooks.logbooks.length === 1 ? "logbook" : "logbooks"}: {verified} verified, {logbooks.logbooks.length - verified} awaiting the site engineer&apos;s review. Latest: {formatProjectDate(logbooks.logbooks[0].log_date)}.
        </p>
      )}
      <p className="pd-card-note">
        <Link className="pd-link-button" href={logbooksPagePath(projectId)}>{canEditLogbooks(role) ? "Upload and review daily logbooks" : "Open the daily logbooks"}</Link>
      </p>
    </section>
  );
}

// The manager's SWA (Excel): the official actual progress starts from it. Its months follow the
// PERT-CPM's dates (else the project's).
async function SwaSection({ project, today }: { project: Project; today: string }) {
  const sheet = await loadProgressSheet(project.id);
  const swaRange = "error" in sheet ? null : scheduleRange(sheet.rows);
  return (
    <div id="swa" className="pd-anchor">
      <ProjectSwaUploads projectId={project.id} startDate={swaRange?.start ?? project.start_date} endDate={swaRange?.end ?? project.end_date} today={today} />
    </div>
  );
}

async function RevisionsSection({ project, role }: { project: Project; role: string }) {
  const revisions = await loadProjectRevisions(project.id);
  return (
    <div id="revisions" className="pd-anchor">
      <PertCpmRevisions
        projectId={project.id}
        revisions={revisions.ok ? revisions.data : []}
        hasBaseline={project.pert_cpm !== null}
        canUpload={canUploadRevision(role)}
        canReview={canReviewRevision(role)}
        error={revisions.ok ? undefined : revisions.message}
      />
    </div>
  );
}

async function MemorandaSection({ projectId, role, today }: { projectId: string; role: string; today: string }) {
  const editMemoranda = canEditMemoranda(role); // the manager: needs the contractor members to send to
  const [memoranda, members, logbooks, progress] = await Promise.all([
    loadProjectMemoranda(projectId),
    editMemoranda ? loadProjectMembers(projectId) : null,
    canViewLogbooks(role) ? loadProjectLogbooks(projectId) : null,
    loadProjectProgress(projectId, today),
  ]);
  return (
    <div id="memoranda" className="pd-anchor">
      <ProjectMemoranda
        projectId={projectId}
        initial={memoranda.ok ? memoranda.data : null}
        initialError={memoranda.ok ? undefined : memoranda.message}
        canEdit={editMemoranda}
        contractors={members?.ok ? members.data.filter((member) => member.role === "contractor") : []}
        dates={logbooks?.ok ? memorandumDates(logbooks.logbooks) : []}
        catchUpPossible={catchUpNeeded(progress)}
      />
    </div>
  );
}

// One card for both official reports: the weekly part, then the monthly part.
async function ReportsSection({ projectId, role }: { projectId: string; role: string }) {
  const generateWeeklyReports = canGenerateWeeklyReports(role);
  const generateMonthlyReports = canGenerateMonthlyReports(role);
  const [weeklyReports, reportWeeks, monthlyReports, reportMonths] = await Promise.all([
    canViewWeeklyReports(role) ? loadWeeklyReports(projectId) : null,
    generateWeeklyReports ? loadWeeklyReportWeeks(projectId) : null,
    canViewMonthlyReports(role) ? loadMonthlyReports(projectId) : null,
    generateMonthlyReports ? loadMonthlyReportMonths(projectId) : null,
  ]);
  return (
    <section id="reports" className="pd-card pd-memo pd-reports pd-anchor" aria-label="Weekly and Monthly Reports">
      <h2>Weekly and Monthly Reports</h2>
      {weeklyReports && (
        <ProjectWeeklyReports
          projectId={projectId}
          initial={weeklyReports.ok ? weeklyReports.data : null}
          initialError={weeklyReports.ok ? (reportWeeks && !reportWeeks.ok ? reportWeeks.message : undefined) : weeklyReports.message}
          canGenerate={generateWeeklyReports}
          weeks={reportWeeks?.ok ? reportWeeks.data : []}
        />
      )}
      {monthlyReports && (
        <ProjectMonthlyReports
          projectId={projectId}
          initial={monthlyReports.ok ? monthlyReports.data : null}
          initialError={monthlyReports.ok ? (reportMonths && !reportMonths.ok ? reportMonths.message : undefined) : monthlyReports.message}
          canGenerate={generateMonthlyReports}
          months={reportMonths?.ok ? reportMonths.data : []}
        />
      )}
    </section>
  );
}
