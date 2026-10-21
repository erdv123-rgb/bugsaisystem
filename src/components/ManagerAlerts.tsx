import Link from "next/link";
import { ALERT_KIND_LABELS, alertSourceLabel } from "@/lib/dashboard-feeds";
import type { ManagerAlert } from "@/lib/dashboard-feeds";
import { formatProjectDate } from "@/lib/project-home";
import "@/styles/dashboards/project-detail.css";
import "@/styles/dashboards/main-dashboard.css";
import { manilaDate } from "@/lib/local-date";

// The manager's Alerts (manager dashboard only; the backend refuses every other role).
// A new PERT-CPM file and a confirmed plan change are separate alerts: a new file alone
// never means the plan changed.
export default function ManagerAlerts({ alerts, error }: { alerts: ManagerAlert[]; error?: string }) {
  return (
    <section className="pd-card md-feed" aria-label="Alerts">
      <h2>Alerts</h2>
      <p className="pd-card-sub">PERT-CPM revisions confirmed as significant plan changes after review (and new files uploaded by contractors before managers took over the uploads).</p>
      {error ? (
        <p className="pd-card-empty">{error}</p>
      ) : alerts.length === 0 ? (
        <p className="pd-card-empty">No alerts yet.</p>
      ) : (
        <ul className="md-feed-list">
          {alerts.map((alert) => (
            <li key={alert.id} className={`md-feed-item md-alert-${alert.kind}`}>
              <p className="md-feed-meta">{ALERT_KIND_LABELS[alert.kind]} · {formatProjectDate(manilaDate(alert.event_date))}</p>
              <p className="md-feed-title"><strong>{alert.title}</strong></p>
              <dl className="md-feed-facts">
                <div><dt>Project</dt><dd><Link href={`/dashboard/projects/${alert.project_id}`}>{alert.project_name}</Link> ({alert.project_code})</dd></div>
                {alertSourceLabel(alert.source) && <div><dt>Source</dt><dd>{alertSourceLabel(alert.source)}{alert.actor ? ` · by ${alert.actor}` : ""}</dd></div>}
                <div><dt>Status</dt><dd>{alert.status}</dd></div>
                {alert.detail && <div><dt>{alert.kind === "plan_change_confirmed" ? "Review note" : "Summary of changes"}</dt><dd>{alert.detail}</dd></div>}
              </dl>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
