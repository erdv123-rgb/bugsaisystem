import ProgressCurve from "@/components/ProgressCurve";
import { formatPercent, formatSigned, PROGRESS_STATUS_LABELS, statusRule, WEIGHTING_LABELS } from "@/lib/progress";
import type { ProjectProgress as Progress, ProgressStatus } from "@/lib/progress";
import { formatProjectDate } from "@/lib/project-home";
import "@/styles/dashboards/project-progress.css";

type Props = { progress: Progress | { error: string } };

// Status shapes, so the status never rests on its color alone.
const STATUS_ICONS: Record<ProgressStatus, string> = { far_ahead: "⇈", ahead: "↑", on_track: "●", behind: "▲", critical: "■" };

// Planned vs. actual progress of the project as of today: planned from the baseline PERT-CPM,
// actual estimated from the work days of VERIFIED Daily Logbooks. Every number comes from the
// backend (services/progress.py); nothing is calculated here. The activities are shown in the
// PERT-CPM layout by PertCpmProgress.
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
          Progress is not available yet. It needs the PERT-CPM schedule (imported by the manager), and verified daily logbooks whose activity lines the site engineer approved as PERT-CPM activities.
        </p>
      </section>
    );
  }
  const recorded = progress.activities.some((activity) => activity.work_days > 0);
  const late = progress.activities.filter((activity) => activity.late_critical);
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
        {statusRule(progress.thresholds)} Actual progress is estimated only from verified daily logbooks
        ({progress.verified_logbooks} verified{progress.last_verified_date ? `, latest ${formatProjectDate(progress.last_verified_date)}` : ""}).
      </p>
      {late.length > 0 && (
        <p className="pd-card-note" role="status">
          <strong className="pg-late">▲ Late critical:</strong> {late.map((row) => `${row.code} ${row.description}`).join("; ")}.
        </p>
      )}
      {!recorded && <p className="pd-card-empty">No work day has been approved yet: approve the AI&apos;s matches of the activity lines on verified daily logbooks.</p>}
      {progress.orphaned.length > 0 && (
        <p className="pd-card-note" role="status">
          Work days on {progress.orphaned.map((item) => item.code).join(", ")} are kept but not counted: {progress.orphaned.length === 1 ? "that activity is" : "those activities are"} no longer in the PERT-CPM.
        </p>
      )}

      <ProgressCurve points={progress.curve} asOf={progress.as_of} />
      <p className="pd-card-note">
        S-curve: the planned line is the cumulative plan of the baseline PERT-CPM. The actual line is estimated day by day from verified daily logbooks
        (approved activity lines, less heavy rain in working hours); it stops at the latest verified logbook, and each dot is a verified logbook.
      </p>
    </section>
  );
}
