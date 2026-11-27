import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import DashboardShell from "@/components/DashboardShell";
import { ExcelFileView } from "@/components/forms/ExcelSheetView";
import { fetchFileFromBackend } from "@/lib/backend";
import { getSignedInUser } from "@/lib/dashboard";
import { isUuid } from "@/lib/ids";
import { formatProjectDate } from "@/lib/project-home";
import { loadProjectDetail, loadSwaUpload } from "@/lib/projects";
import { canUploadSwa, checksSummary, percent, swaFileUrl } from "@/lib/swa-uploads";
import "@/styles/dashboards/project-detail.css";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Monthly SWA" };

// An uploaded SWA's Excel file, drawn as Excel shows it (every sheet, with tabs; the month's sheet
// that was read opens first), with a download link. Its checks stay on the project page (click the
// warnings there). Only the manager (the backend checks again).
export default async function SwaFilePage({ params }: { params: Promise<{ projectId: string; uploadId: string }> }) {
  const user = await getSignedInUser();
  if (!user) redirect("/");
  if (user.role === "pending") redirect("/dashboard/pending");
  const { projectId, uploadId } = await params;
  if (!isUuid(projectId) || !isUuid(uploadId)) notFound();
  if (!canUploadSwa(user.role)) redirect(`/dashboard/projects/${projectId}`);
  const [project, upload] = await Promise.all([loadProjectDetail(projectId), loadSwaUpload(projectId, uploadId)]);
  if (project === "not-found" || upload === "not-found") notFound();
  if ("error" in project) throw new Error(project.error);
  if ("error" in upload) throw new Error(upload.error);
  const data = upload.has_file ? await fetchFileFromBackend(`/api/v1/projects/${project.id}/swa/${upload.id}/file`) : null;

  return (
    <DashboardShell className="dash-project" kicker="Monthly Statement of Work Accomplished (SWA)" title={upload.filename}
      intro={`${project.name} · as of ${formatProjectDate(upload.as_of)} · Actual ${percent(upload.actual_percent)} · ${checksSummary(upload.checks)}`}
      username={user.username} role={user.role}>
      <div className="pd">
        <div className="pd-back-row">
          <Link className="pd-back" href={`/dashboard/projects/${project.id}?section=swa`}>
            <svg aria-hidden="true" viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d="M13 8H3M7.5 3.5 3 8l4.5 4.5" /></svg>
            Back to the project
          </Link>
          {upload.has_file && <a className="pd-link-button" href={swaFileUrl(project.id, upload.id)} download>Download the Excel</a>}
        </div>
        <section className="pd-card swa-file" aria-label="SWA Excel file">
          {upload.sheet && <p className="pd-card-note">Read from the sheet &quot;{upload.sheet}&quot; (shown first). The other sheets are in the tabs at the bottom.</p>}
          {!upload.has_file ? (
            <p className="pd-card-empty">This SWA was uploaded before the Excel files were kept. Upload it again (same reporting date) on the project page to see its Excel here.</p>
          ) : data === null ? (
            <p className="pd-location-error" role="alert">The Excel file could not be loaded. Try again, or download it.</p>
          ) : (
            <ExcelFileView data={data} initialSheet={upload.sheet || undefined} />
          )}
        </section>
      </div>
    </DashboardShell>
  );
}
