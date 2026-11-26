"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { requestJson } from "@/lib/api-client";
import { confirmDialog } from "@/lib/confirm-dialog";
import { manilaDate, manilaTime } from "@/lib/local-date";
import { groupByMonth, monthLabel, monthlyReportPagePath, monthlyReportsUrl, parseMonthlyReport } from "@/lib/monthly-reports";
import type { MonthlyReportMonth, MonthlyReportSummary } from "@/lib/monthly-reports";
import { formatProjectDate } from "@/lib/project-home";

type Props = {
  projectId: string;
  /** Loaded with the page; null when that failed (initialError says why). */
  initial: MonthlyReportSummary[] | null;
  initialError?: string;
  canGenerate: boolean;
  /** The months with verified logbooks (manager only), latest first. */
  months: MonthlyReportMonth[];
};

// Monthly Progress Reports: the manager picks a calendar month with verified logbooks and
// generates its report (as of the month's last day, or today), built by the system from the
// verified data, the PERT-CPM and the latest contract changes (no AI). Every generation is kept;
// the manager and the project's site engineer and contractor open and print them.
export default function ProjectMonthlyReports({ projectId, initial, initialError = "", canGenerate, months }: Props) {
  const router = useRouter();
  const [month, setMonth] = useState(months[0]?.month_start ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(initialError);
  const groups = groupByMonth(initial ?? []);

  async function generate() {
    setBusy(true);
    setError("");
    const response = await requestJson<unknown>(
      monthlyReportsUrl(projectId),
      { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ month_start: month }) },
      "The report could not be generated.",
    );
    if (!response.ok) {
      setBusy(false);
      if (response.status === 401) return router.replace("/");
      return setError(response.message);
    }
    const report = parseMonthlyReport(response.data);
    if (report) router.push(monthlyReportPagePath(projectId, report.id));
    else setBusy(false);
  }

  // Managers only (canGenerate); the backend refuses everyone else. The contract changes stay.
  async function remove(reportId: string) {
    if (!(await confirmDialog("Delete this monthly report? This cannot be undone.", { title: "Delete monthly report", okLabel: "Delete", danger: true }))) return;
    setBusy(true);
    setError("");
    const response = await requestJson<unknown>(monthlyReportsUrl(projectId, reportId), { method: "DELETE" }, "The report could not be deleted.");
    setBusy(false);
    if (!response.ok) {
      if (response.status === 401) return router.replace("/");
      return setError(response.message);
    }
    router.refresh();
  }

  return (
    // A part of the project page's "Weekly and Monthly Reports" card (not a card of its own).
    <section className="pd-report-part" aria-label="Monthly Progress Reports">
      <h3 className="pd-report-title">Monthly Progress Reports</h3>
      <p className="pd-card-sub">
        The official monthly report for a calendar month: planned from the PERT-CPM, actual from that month&apos;s uploaded monthly
        Statement of Work Accomplished (SWA), with the verified daily logbooks and the contract changes. Open a report to print it or save it as PDF.
      </p>

      {canGenerate && (
        <div className="pd-memo-actions">
          <label>
            Month
            <select value={month} onChange={(event) => setMonth(event.target.value)} disabled={busy || months.length === 0}>
              {months.length === 0 && <option value="">No month with a verified logbook yet</option>}
              {months.map((item) => (
                <option key={item.month_start} value={item.month_start}>
                  MPR No. {item.mpr_no}: {monthLabel(item.month_start)}, as of {formatProjectDate(item.as_of)} ({item.logbook_days} verified {item.logbook_days === 1 ? "logbook" : "logbooks"})
                </option>
              ))}
            </select>
          </label>
          <button type="button" className="pd-small-button" onClick={() => void generate()} disabled={busy || !month}>
            {busy ? "Generating…" : "Generate"}
          </button>
        </div>
      )}
      {error && <p className="pd-location-error" role="alert">{error}</p>}

      <h4 className="pd-memo-heading">Saved reports ({initial?.length ?? 0})</h4>
      {groups.length === 0 ? (
        <p className="pd-card-empty">No monthly report has been generated yet.</p>
      ) : (
        <div className="pd-memo-history">
          <table>
            <thead>
              <tr><th>MPR No.</th><th>Month</th><th>Generated (as of)</th></tr>
            </thead>
            <tbody>
              {groups.map((group) => (
                // The whole row pops out on hover and opens the latest report when clicked (the links
                // and Delete buttons inside still do their own thing; the links serve the keyboard).
                <tr key={group.month_start} className="pd-report-row"
                  onClick={(event) => { if (!(event.target as HTMLElement).closest("a, button")) router.push(monthlyReportPagePath(projectId, group.reports[0].id)); }}>
                  <td>{group.mpr_no}</td>
                  <td>{monthLabel(group.month_start)}</td>
                  <td>
                    {group.reports.map((report, index) => (
                      <span key={report.id}>
                        {index > 0 && " · "}
                        <Link href={monthlyReportPagePath(projectId, report.id)}>
                          {formatProjectDate(manilaDate(report.created_at))} {manilaTime(report.created_at)}
                        </Link>
                        {` (as of ${formatProjectDate(report.as_of)})`}
                        {index === 0 && group.reports.length > 1 && " (latest)"}
                        {canGenerate && (
                          <>
                            {" "}
                            <button type="button" className="pd-small-button" onClick={() => void remove(report.id)} disabled={busy}>Delete</button>
                          </>
                        )}
                      </span>
                    ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
