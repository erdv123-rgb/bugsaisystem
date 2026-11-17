import type { ReactNode } from "react";
import Link from "next/link";
import ProgressCurve from "@/components/ProgressCurve";
import {
  formatPercent,
  formatSigned,
  hasApprovedWorkDays,
  matchLinesPath,
  NO_APPROVED_LOGBOOK,
  plannedOnly,
  PROGRESS_STATUS_LABELS,
  statusRule,
  WEIGHTING_LABELS,
} from "@/lib/progress";
import type { ProjectProgress as Progress, ProgressStatus } from "@/lib/progress";
import { formatProjectDate } from "@/lib/project-home";
import "@/styles/dashboards/project-progress.css";

type Props = {
  progress: Progress | { error: string };
  projectId: string;
  /** The activities, planned vs. actual, in the PERT-CPM layout (PertCpmProgress). */
  children: ReactNode;
};

// Status shapes, so the status never rests on its color alone.
const STATUS_ICONS: Record<ProgressStatus, string> = { far_ahead: "⇈", ahead: "↑", on_track: "●", behind: "▲", critical: "■" };

// The project's Progress section, in this order: planned / actual / slippage as of today, the
// activities planned vs. actual in the PERT-CPM layout (children), and the S-curve. Planned
// comes from the baseline PERT-CPM, actual is estimated from the work days of VERIFIED Daily
// Logbooks. Every number comes from the backend (services/progress.py); nothing is calculated
// here, and the S-curve is drawn only from the backend's daily values. Before the first approved
// logbook match, actual, slippage and status show "—" and the S-curve has the planned line only.
export default function ProjectProgress({ progress, projectId, children }: Props) {
  const ready = !("error" in progress) && progress.available && progress.status !== null ? progress : null;
  const recorded = ready !== null && hasApprovedWorkDays(ready);
  return (
    <section className="pd-card pg" aria-label="Progress">
      <div className="pd-card-head">
        <h2>{ready ? `Progress as of ${formatProjectDate(ready.as_of)}` : "Progress"}</h2>
        {ready?.status && !recorded && <strong className="pg-status" title={NO_APPROVED_LOGBOOK}>—</strong>}
        {ready?.status && recorded && (
          <strong className={`pg-status pg-${ready.status}`}>
            <span aria-hidden="true">{STATUS_ICONS[ready.status]}</span> {PROGRESS_STATUS_LABELS[ready.status]}
          </strong>
        )}
      </div>
      {"error" in progress ? (
        <p className="pd-card-empty">{progress.error}</p>
      ) : !ready ? (
        <p className="pd-card-empty">
          Progress is not available yet. It needs the PERT-CPM schedule (read from the baseline the manager uploads), and verified daily logbooks whose activity lines the site engineer approved as PERT-CPM activities.
        </p>
      ) : (
        <Figures progress={ready} projectId={projectId} recorded={recorded} />
      )}

      <div className="pg-part">{children}</div>

      <h3 className="pg-part-title pg-part-break">S-curve</h3>
      {ready && ready.curve.length > 0 ? (
        <>
          <ProgressCurve points={recorded ? ready.curve : plannedOnly(ready.curve)} asOf={ready.as_of} />
          <p className="pd-card-note">
            S-curve: the planned line is the cumulative plan of the baseline PERT-CPM. The actual line is estimated day by day from verified daily logbooks
            (approved activity lines, less heavy rain in working hours); it stops at the latest verified logbook, and each dot is a verified logbook.
            {!recorded && ` ${NO_APPROVED_LOGBOOK}: only the planned line is drawn.`}
          </p>
        </>
      ) : (
        <p className="pd-card-empty">No S-curve yet. It is drawn only from the baseline PERT-CPM schedule and the verified daily logbooks, once the schedule exists.</p>
      )}
    </section>
  );
}

function Figures({ progress, projectId, recorded }: { progress: Progress; projectId: string; recorded: boolean }) {
  const unmatched = progress.unmatched_logbooks;
  const late = progress.activities.filter((activity) => activity.late_critical);
  return (
    <>
      <dl className="pg-figures">
        <div><dt>Planned</dt><dd>{formatPercent(progress.planned_percent)}</dd></div>
        {recorded ? (
          <>
            <div><dt>Actual</dt><dd>{formatPercent(progress.actual_percent)}</dd></div>
            <div><dt>Slippage</dt><dd>{formatSigned(progress.slippage ?? 0)} <small>percentage points</small></dd></div>
          </>
        ) : (
          <>
            <div><dt>Actual</dt><dd>— <small>{NO_APPROVED_LOGBOOK}</small></dd></div>
            <div><dt>Slippage</dt><dd>—</dd></div>
          </>
        )}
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
      {!recorded && <p className="pd-card-empty">No work day has been approved yet: approve the service&apos;s matches of the activity lines on verified daily logbooks.</p>}
      {unmatched.length > 0 && (
        <div className="pd-card-note" role="status">
          <strong>
            {unmatched.length} verified {unmatched.length === 1 ? "logbook has" : "logbooks have"} lines that were never matched to the PERT-CPM.
          </strong>{" "}
          They count only after their lines are matched and approved; matching runs only when requested.
          <ul className="pg-unmatched">
            {unmatched.map((logbook) => (
              <li key={logbook.id}>
                <Link href={matchLinesPath(projectId, logbook.id)}>{formatProjectDate(logbook.log_date)}: Match lines</Link>
              </li>
            ))}
          </ul>
        </div>
      )}
      {progress.orphaned.length > 0 && (
        <p className="pd-card-note" role="status">
          Work days on {progress.orphaned.map((item) => item.code).join(", ")} are kept but not counted: {progress.orphaned.length === 1 ? "that activity is" : "those activities are"} no longer in the PERT-CPM.
        </p>
      )}
    </>
  );
}
