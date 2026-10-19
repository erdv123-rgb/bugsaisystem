import ProgressCurve from "@/components/ProgressCurve";
import { formatPercent, formatSigned, PROGRESS_STATUS_LABELS, statusRule, WEIGHTING_LABELS } from "@/lib/progress";
import type { ProjectProgress as Progress, ProgressStatus } from "@/lib/progress";
import { formatProjectDate } from "@/lib/project-home";
import "@/styles/dashboards/project-progress.css";

type Props = { progress: Progress | { error: string } };

// Status shapes, so the status never rests on its color alone.
const STATUS_ICONS: Record<ProgressStatus, string> = { far_ahead: "⇈", ahead: "↑", on_track: "●", behind: "▲", critical: "■" };

// Planned vs. actual progress of the project as of today, from the contractor's PERT-CPM and the
// accomplishment recorded on VERIFIED Daily Logbooks. Every number comes from the backend
// (services/progress.py); nothing is estimated here.
export default function ProjectProgress({ progress }: Props) {
  if ("error" in progress) {
    return (
      <section className="pd-card" aria-label="Progress">
        <h2>Progress</h2>
        <p className="pd-card-empty">{progress.error}</p>
      </section>
    );
  }
  if (!progress.available || progress.status === null) {
    return (
      <section className="pd-card" aria-label="Progress">
        <h2>Progress</h2>
        <p className="pd-card-empty">
          Progress is not available yet. It needs the PERT-CPM activities (entered by the manager), and accomplishment recorded by the site engineer on the activity lines of verified daily logbooks.
        </p>
      </section>
    );
  }
  const recorded = progress.activities.some((activity) => activity.actual_start !== null) || progress.actual_percent !== 0;
  return (
    <section className="pd-card pg" aria-label="Progress">
      <div className="pd-card-head">
        <h2>Progress as of {formatProjectDate(progress.as_of)}</h2>
        <strong className={`pg-status pg-${progress.status}`}>
          <span aria-hidden="true">{STATUS_ICONS[progress.status]}</span> {PROGRESS_STATUS_LABELS[progress.status]}
        </strong>
      </div>
      <dl className="pg-figures">
        <div><dt>Planned</dt><dd>{formatPercent(progress.planned_percent)}</dd></div>
        <div><dt>Actual</dt><dd>{formatPercent(progress.actual_percent)}</dd></div>
        <div><dt>Slippage</dt><dd>{formatSigned(progress.slippage ?? 0)} <small>percentage points</small></dd></div>
      </dl>
      <p className="pd-card-note">
        {progress.weighting ? `${WEIGHTING_LABELS[progress.weighting]}. ` : ""}
        {statusRule(progress.thresholds)} Actual progress counts only accomplishment recorded on verified daily logbooks
        ({progress.verified_logbooks} verified{progress.last_verified_date ? `, latest ${formatProjectDate(progress.last_verified_date)}` : ""}).
      </p>
      {!recorded && <p className="pd-card-empty">No accomplishment has been recorded yet: link the activity lines of verified daily logbooks to the PERT-CPM.</p>}
      {progress.orphaned.length > 0 && (
        <p className="pd-card-note" role="status">
          Progress recorded for {progress.orphaned.map((item) => item.code).join(", ")} is kept but not counted: {progress.orphaned.length === 1 ? "that activity is" : "those activities are"} no longer in the PERT-CPM.
        </p>
      )}

      <ProgressCurve points={progress.curve} asOf={progress.as_of} />

      <div className="pg-table-wrap">
        <table className="pg-table">
          <caption>Activities: planned and actual progress</caption>
          <thead>
            <tr>
              <th scope="col">Code</th>
              <th scope="col">Activity</th>
              <th scope="col" className="pg-num">Weight</th>
              <th scope="col" className="pg-num">Planned</th>
              <th scope="col" className="pg-num">Actual</th>
              <th scope="col">Actual start</th>
              <th scope="col">Actual finish</th>
              <th scope="col" className="pg-num">Delay (days)</th>
              <th scope="col">Critical path</th>
            </tr>
          </thead>
          <tbody>
            {progress.activities.map((row) => (
              <tr key={row.code} className={row.late_critical ? "pg-row-late" : undefined}>
                <th scope="row">{row.code}</th>
                <td>
                  {row.description}
                  {row.over_recorded && <small className="pg-warn"> More than 100% recorded after the activity&apos;s quantity changed; shown as 100%.</small>}
                  {row.unusable_entries > 0 && <small className="pg-warn"> {row.unusable_entries} quantity {row.unusable_entries === 1 ? "entry is" : "entries are"} not counted: the activity has no quantity any more.</small>}
                </td>
                <td className="pg-num">{formatPercent(row.weight_percent)}</td>
                <td className="pg-num">{formatPercent(row.planned_percent)}</td>
                <td className="pg-num">{formatPercent(row.actual_percent)}</td>
                <td>{row.actual_start ? formatProjectDate(row.actual_start) : "—"}</td>
                <td>{row.actual_finish ? formatProjectDate(row.actual_finish) : row.forecast_finish ? `Forecast ${formatProjectDate(row.forecast_finish)}` : "—"}</td>
                <td className="pg-num">{row.delay_days}</td>
                <td>{row.late_critical ? <strong className="pg-late">▲ Late critical</strong> : row.is_critical ? "Critical" : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
