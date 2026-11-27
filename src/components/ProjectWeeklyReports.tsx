"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { requestJson } from "@/lib/api-client";
import { confirmDialog } from "@/lib/confirm-dialog";
import { manilaDate, manilaTime } from "@/lib/local-date";
import { formatProjectDate } from "@/lib/project-home";
import { parseReport, weeklyReportPagePath, weeklyReportRows, weeklyReportsUrl } from "@/lib/weekly-reports";
import type { WeeklyReportSummary, WeeklyReportWeek } from "@/lib/weekly-reports";

type Props = {
  projectId: string;
  /** Loaded with the page; null when that failed (initialError says why). */
  initial: WeeklyReportSummary[] | null;
  initialError?: string;
  canGenerate: boolean;
  /** The weeks with verified logbooks (manager only), latest first. */
  weeks: WeeklyReportWeek[];
};

const period = (start: string, end: string) => `${formatProjectDate(start)} – ${formatProjectDate(end)}`;

// Weekly Accomplishment Reports (SD-ECO-ECO-009): the manager picks a week with verified
// logbooks and generates its report, built by the system from the verified data (no AI). Every
// generation is kept; the manager and the project's site engineer and contractor open and print
// them in the official layout.
export default function ProjectWeeklyReports({ projectId, initial, initialError = "", canGenerate, weeks }: Props) {
  const router = useRouter();
  const [week, setWeek] = useState(weeks[0]?.week_start ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(initialError);
  const rows = weeklyReportRows(initial ?? []);

  async function generate() {
    setBusy(true);
    setError("");
    const response = await requestJson<unknown>(
      weeklyReportsUrl(projectId),
      { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ week_start: week }) },
      "The report could not be generated.",
    );
    if (!response.ok) {
      setBusy(false);
      if (response.status === 401) return router.replace("/");
      return setError(response.message);
    }
    const report = parseReport(response.data);
    if (report) router.push(weeklyReportPagePath(projectId, report.id));
    else setBusy(false);
  }

  // Managers only (canGenerate); the backend refuses everyone else.
  async function remove(reportId: string) {
    if (!(await confirmDialog("Delete this weekly report? This cannot be undone.", { title: "Delete weekly report", okLabel: "Delete", danger: true }))) return;
    setBusy(true);
    setError("");
    const response = await requestJson<unknown>(weeklyReportsUrl(projectId, reportId), { method: "DELETE" }, "The report could not be deleted.");
    setBusy(false);
    if (!response.ok) {
      if (response.status === 401) return router.replace("/");
      return setError(response.message);
    }
    router.refresh();
  }

  return (
    // A part of the project page's "Weekly and Monthly Reports" card (not a card of its own).
    <section className="pd-report-part" aria-label="Weekly Accomplishment Reports">
      <h3 className="pd-report-title">Weekly Accomplishment Reports</h3>
      <p className="pd-card-sub">
        The official weekly report (SD-ECO-ECO-009) for a Monday–Sunday week, filled in from the verified daily logbooks of that
        week and the PERT-CPM. Open a report to print it or save it as PDF.
      </p>

      {canGenerate && (
        <div className="pd-memo-actions">
          <label>
            Week
            <select value={week} onChange={(event) => setWeek(event.target.value)} disabled={busy || weeks.length === 0}>
              {weeks.length === 0 && <option value="">No week with a verified logbook yet</option>}
              {weeks.map((item) => (
                <option key={item.week_start} value={item.week_start}>
                  WAR No. {item.war_no}: {period(item.week_start, item.week_end)} ({item.logbook_days} verified {item.logbook_days === 1 ? "logbook" : "logbooks"})
                </option>
              ))}
            </select>
          </label>
          <button type="button" className="pd-small-button" onClick={() => void generate()} disabled={busy || !week}>
            {busy ? "Generating…" : "Generate"}
          </button>
        </div>
      )}
      {error && <p className="pd-location-error" role="alert">{error}</p>}

      <h4 className="pd-memo-heading">Saved reports ({initial?.length ?? 0})</h4>
      {rows.length === 0 ? (
        <p className="pd-card-empty">No weekly report has been generated yet.</p>
      ) : (
        <div className="pd-memo-history">
          <table className="pd-report-table">
            <thead>
              <tr><th>WAR No.</th><th>Reporting period</th><th>Generated</th>{canGenerate && <th aria-label="Actions" />}</tr>
            </thead>
            <tbody>
              {rows.map(({ report, older }) => (
                // One row per WAR No. (its newest report): the whole row lights up on hover and opens it
                // when clicked (Delete and the older versions do their own thing; the link serves the keyboard).
                <tr key={report.id} className="pd-report-row"
                  onClick={(event) => { if (!(event.target as HTMLElement).closest("a, button, details")) router.push(weeklyReportPagePath(projectId, report.id)); }}>
                  <td className="pd-report-no">{report.war_no}.</td>
                  <td>
                    <Link href={weeklyReportPagePath(projectId, report.id)}>{period(report.week_start, report.week_end)}</Link>
                    {older.length > 0 && (
                      <details className="pd-report-older">
                        <summary>{older.length} older {older.length === 1 ? "version" : "versions"}</summary>
                        <ul>
                          {older.map((item) => (
                            <li key={item.id}>
                              <Link href={weeklyReportPagePath(projectId, item.id)}>{formatProjectDate(manilaDate(item.created_at))} {manilaTime(item.created_at)}</Link>
                              {canGenerate && <button type="button" className="pd-small-button" onClick={() => void remove(item.id)} disabled={busy}>Delete</button>}
                            </li>
                          ))}
                        </ul>
                      </details>
                    )}
                  </td>
                  <td data-label="Generated">{formatProjectDate(manilaDate(report.created_at))} {manilaTime(report.created_at)}</td>
                  {canGenerate && (
                    <td className="pd-report-actions">
                      <button type="button" className="pd-small-button" onClick={() => void remove(report.id)} disabled={busy}>Delete</button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
