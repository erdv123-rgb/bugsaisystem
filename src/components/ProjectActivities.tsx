import Link from "next/link";
import { CRITICAL_PATH_NOT_AVAILABLE, floatLabel, formatAmount, SCHEDULE_SOURCE_LABELS, scheduleSetupUrl, WORK_SETTING_LABELS } from "@/lib/project-activities";
import type { ProjectActivities as Activities } from "@/lib/project-activities";
import { formatProjectDate } from "@/lib/project-home";
import "@/styles/dashboards/project-activities.css";
import { manilaDate } from "@/lib/local-date";

type Props = {
  projectId: string;
  data: Activities | { error: string };
  /** The signed-in user is a manager (the backend allows only managers to save). */
  canEdit: boolean;
};

// The project's PERT-CPM activities, imported by a manager from the item table of the
// contractor's PERT-CPM Excel/CSV file. The planned dates come from the file (CPM from its
// predecessors, its Start/Finish columns or its bar chart); without dependencies, float and the
// critical path are not available. Everyone (contractors too) views them read-only; managers
// import the schedule on its own page (Schedule setup).
export default function ProjectActivities({ projectId, data, canEdit }: Props) {
  const editUrl = scheduleSetupUrl(projectId);
  if ("error" in data) {
    return (
      <section className="pd-card" aria-label="PERT-CPM activities">
        <h2>PERT-CPM activities</h2>
        <p className="pd-card-empty">{data.error}</p>
      </section>
    );
  }
  const { activities, summary } = data;
  return (
    <section className="pd-card pa-card" aria-label="PERT-CPM activities">
      <div className="pd-card-head">
        <h2>PERT-CPM activities</h2>
        {canEdit && data.has_pert_cpm_file && (
          <Link className="pa-button-link" href={editUrl}>{activities.length ? "Re-import schedule" : "Set up schedule"}</Link>
        )}
      </div>

      {activities.length === 0 || !summary ? (
        <p className="pd-card-empty">
          No schedule has been imported yet.{" "}
          {!data.has_pert_cpm_file
            ? "The original PERT-CPM file must be uploaded before its schedule can be imported."
            : canEdit
              ? "Use “Set up schedule” to import the schedule from the contractor's PERT-CPM Excel or CSV file."
              : "The manager imports it from the contractor's PERT-CPM file."}
        </p>
      ) : (
        <>
          <p className="pa-source">
            Saved by {data.entered_by}{data.saved_at ? ` on ${formatProjectDate(manilaDate(data.saved_at))}` : ""}. {data.source ? SCHEDULE_SOURCE_LABELS[data.source] : ""} The uploaded file is not changed.
          </p>
          {summary.exceeds_end_date && summary.planned_finish && (
            <p className="pa-warning" role="alert">
              The schedule finishes on {formatProjectDate(summary.planned_finish)}, {summary.days_beyond_end} days after the project end date ({formatProjectDate(summary.project_end_date)}).
            </p>
          )}
          <dl className="pa-summary">
            <div><dt>Activities</dt><dd>{summary.activity_count}</dd></div>
            <div><dt>Duration</dt><dd>{summary.project_duration_days} days</dd></div>
            <div><dt>Planned finish</dt><dd>{summary.planned_finish ? formatProjectDate(summary.planned_finish) : "—"}</dd></div>
            <div><dt>Critical path</dt><dd>{summary.critical_path === null ? CRITICAL_PATH_NOT_AVAILABLE : summary.critical_path.join(" → ") || "—"}</dd></div>
            <div><dt>Planned cost</dt><dd>{summary.total_amount !== null ? `${formatAmount(summary.total_amount)} (${summary.activities_with_cost} of ${summary.activity_count} activities)` : "Not entered"}</dd></div>
          </dl>
          <div className="pa-table-wrap">
            <table className="pa-table">
              <thead>
                <tr>
                  <th scope="col">Code</th>
                  <th scope="col">Activity</th>
                  <th scope="col">Days</th>
                  <th scope="col">Depends on</th>
                  <th scope="col">Planned start</th>
                  <th scope="col">Planned finish</th>
                  <th scope="col">Float</th>
                  <th scope="col">Setting</th>
                  <th scope="col">Planned cost</th>
                </tr>
              </thead>
              <tbody>
                {activities.map((activity) => (
                  <tr key={activity.code} className={activity.is_critical ? "pa-critical" : undefined}>
                    <th scope="row">{activity.code}</th>
                    <td>
                      {activity.description}
                      {(activity.item_no || activity.work_group) && <span className="pa-muted">{[activity.item_no && `Item ${activity.item_no}`, activity.work_group].filter(Boolean).join(" · ")}</span>}
                    </td>
                    <td>{activity.duration_days}</td>
                    <td>{activity.predecessors.join(", ") || "—"}</td>
                    <td>{formatProjectDate(activity.planned_start)}</td>
                    <td>{formatProjectDate(activity.planned_finish)}</td>
                    <td>{floatLabel(activity)}</td>
                    <td>{activity.work_setting ? WORK_SETTING_LABELS[activity.work_setting] : "—"}</td>
                    <td>{activity.amount !== null ? formatAmount(activity.amount) : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}
