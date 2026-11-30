import Link from "next/link";
import { ALERT_KIND_LABELS, alertSourceLabel, slippageNote } from "@/lib/dashboard-feeds";
import type { AlertProject, DashboardAlert, SlippageFacts, WeatherFacts } from "@/lib/dashboard-feeds";
import { formatProjectDate } from "@/lib/project-home";
import { formatPercent, formatSigned } from "@/lib/progress";
import { forecastDayLabel } from "@/lib/weather";
import "@/styles/dashboards/project-detail.css";
import "@/styles/dashboards/main-dashboard.css";
import { manilaDate } from "@/lib/local-date";

type Props = { alerts: DashboardAlert[]; weatherUnavailable?: AlertProject[]; error?: string };

// The main dashboard's Alerts, each labelled with its project: slippage and severe weather now
// (worked out by the backend on each load) and PERT-CPM changes. Managers get every project;
// site engineers and contractors their own projects, and of the PERT-CPM alerts only confirmed
// plan changes (the backend decides). A new PERT-CPM file and a confirmed plan change are
// separate alerts: a new file alone never means the plan changed.
export default function Alerts({ alerts, weatherUnavailable = [], error }: Props) {
  return (
    <section className="pd-card md-feed" aria-label="Alerts">
      <h2>Alerts</h2>
      {error ? (
        <p className="pd-card-empty">{error}</p>
      ) : alerts.length === 0 ? (
        <p className="pd-card-empty">No alerts right now.</p>
      ) : (
        <ul className="md-feed-list">
          {alerts.map((alert) => (
            <li key={alert.id} className={`md-feed-item md-alert md-alert-${alert.kind}`}>
              <AlertIcon kind={alert.kind} />
              <div className="md-alert-body">
                <p className="md-feed-meta">{ALERT_KIND_LABELS[alert.kind]}</p>
                <p className="md-feed-title"><strong>{alert.title}</strong></p>
                <p className="md-alert-when">
                  {alertWhen(alert)} · <Link href={`/dashboard/projects/${alert.project_id}`}>{alert.project_name}</Link> ({alert.project_code})
                </p>
                {/* The figures behind the alert, one click away. */}
                <details className="md-alert-details">
                  <summary>Details</summary>
                  <dl className="md-feed-facts">
                    {alert.slippage ? (
                      <SlippageFactsList facts={alert.slippage} />
                    ) : alert.weather ? (
                      <WeatherFactsList facts={alert.weather} status={alert.status} />
                    ) : (
                      <>
                        {alertSourceLabel(alert.source) && <div><dt>Source</dt><dd>{alertSourceLabel(alert.source)}{alert.actor ? ` · by ${alert.actor}` : ""}</dd></div>}
                        <div><dt>Status</dt><dd>{alert.status}</dd></div>
                        {alert.detail && <div><dt>{alert.kind === "plan_change_confirmed" ? "Review note" : "Summary of changes"}</dt><dd>{alert.detail}</dd></div>}
                      </>
                    )}
                  </dl>
                  {alert.weather && <PlannedActivities facts={alert.weather} />}
                </details>
              </div>
            </li>
          ))}
        </ul>
      )}
      {!error && weatherUnavailable.length > 0 && (
        <p className="md-alert-note" role="status">
          The weather forecast could not be checked for {weatherUnavailable.map((project) => `${project.project_name} (${project.project_code})`).join(", ")}. Please try again later.
        </p>
      )}
    </section>
  );
}

// A small picture for the kind of alert (decorative: the kind is written beside it).
const ALERT_ICONS: Record<DashboardAlert["kind"], string> = {
  slippage_behind: "M5 7h14l-7 11z",
  slippage_critical: "M5 7h14l-7 11z",
  weather_storm: "M3 12a9 9 0 0 1 18 0zM12 12v6a2 2 0 0 0 4 0",
  weather_heat: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M5 19l2-2M17 7l2-2",
  pert_cpm_uploaded: "M7 3h7l5 5v13H7zM14 3v5h5",
  plan_change_confirmed: "M4 20h4L19 9l-4-4L4 16zM13 7l4 4",
};

function AlertIcon({ kind }: { kind: DashboardAlert["kind"] }) {
  const filled = kind === "slippage_behind" || kind === "slippage_critical";
  return (
    <span className="md-alert-icon" aria-hidden="true">
      <svg viewBox="0 0 24 24" focusable="false" className={filled ? "is-filled" : undefined}>
        <path d={ALERT_ICONS[kind]} />
      </svg>
    </span>
  );
}

/** The forecast day, the progress as-of date, or the date of a PERT-CPM alert. */
function alertWhen(alert: DashboardAlert): string {
  if (alert.weather) return forecastDayLabel(alert.weather.forecast_date);
  if (alert.slippage) return `as of ${formatProjectDate(alert.slippage.as_of)}`;
  return formatProjectDate(manilaDate(alert.event_date));
}

// The figures as on the progress card: slippage in percentage points, with a true minus sign.
function SlippageFactsList({ facts }: { facts: SlippageFacts }) {
  const note = slippageNote(facts, formatProjectDate);
  return (
    <>
      <div><dt>Planned</dt><dd>{formatPercent(facts.planned_percent)}</dd></div>
      <div><dt>Actual</dt><dd>{formatPercent(facts.actual_percent)}</dd></div>
      <div><dt>Slippage</dt><dd><strong>{formatSigned(facts.slippage)}</strong> <small>percentage points</small></dd></div>
      <div>
        <dt>Latest SWA</dt>
        <dd>{facts.latest_swa_date ? formatProjectDate(facts.latest_swa_date) : "None yet"}</dd>
      </div>
      <div>
        <dt>Latest verified logbook</dt>
        <dd>{facts.latest_verified_date ? formatProjectDate(facts.latest_verified_date) : "None yet"}{` · ${facts.verified_logbooks} verified`}</dd>
      </div>
      {note && <div><dt>Note</dt><dd>{note}</dd></div>}
    </>
  );
}

function WeatherFactsList({ facts, status }: { facts: WeatherFacts; status: string }) {
  return (
    <>
      <div><dt>Forecast date</dt><dd>{formatProjectDate(facts.forecast_date)}</dd></div>
      <div><dt>Condition</dt><dd>{facts.conditions.join("; ")}</dd></div>
      {facts.stale && <div><dt>Forecast</dt><dd>{status}</dd></div>}
    </>
  );
}

// As on the Weather Recommendations cards: the outdoor or critical activities planned that day.
function PlannedActivities({ facts }: { facts: WeatherFacts }) {
  if (!facts.has_schedule) {
    return <p className="md-alert-activities">The PERT-CPM schedule has not been set up for this project yet, so no activities are linked to this day.</p>;
  }
  if (facts.activities.length === 0) {
    return <p className="md-alert-activities">No outdoor or critical PERT-CPM activity is planned for this day.</p>;
  }
  return (
    <div className="md-alert-activities">
      <p>Activities planned this day to review:</p>
      <ul>
        {facts.activities.map((activity) => (
          <li key={activity.code} title={activity.reason}>
            <span className="pd-note-code">{activity.code}</span> {activity.description}
            {activity.is_critical && <span className="pd-note-tags"><span className="pd-tag pd-tag-critical">Critical</span></span>}
          </li>
        ))}
      </ul>
    </div>
  );
}
