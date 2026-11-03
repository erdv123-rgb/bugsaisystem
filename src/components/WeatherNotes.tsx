import { ACTIVITY_SETTING_LABELS, forecastDayLabel } from "@/lib/weather";
import type { ActivityAtRisk, WeatherAdvisory } from "@/lib/weather";

// Weather notes for the Site Engineer and Manager (the backend sends them only to admins,
// managers and site engineers), one card per day, with the imported PERT-CPM activities planned
// that day that are outdoor or critical. Decision support only: nothing here stops or reschedules
// work. An activity's setting comes from the PERT-CPM file, or is marked "likely outdoor" when it
// was recognised from the description; project data that is not used is listed instead of guessed.

type Props = { advisories: WeatherAdvisory[]; activities: ActivityAtRisk[]; hasSchedule: boolean; missing: string[] };

// The card's colour follows the day's most serious note.
const SEVERITY = ["thunderstorm", "heavy-rain", "strong-wind", "rain-likely", "heat"];

export default function WeatherNotes({ advisories, activities, hasSchedule, missing }: Props) {
  const days = [...new Set(advisories.map((note) => note.date))];
  return (
    <section className="pd-card pd-notes" aria-label="Weather notes for site planning">
      <h2>Weather notes for site planning</h2>
      <p className="pd-card-sub">Decision support for the Site Engineer and Manager. A forecast is not a guarantee, and no activity is stopped or rescheduled automatically.</p>
      {advisories.length === 0 ? (
        <p className="pd-card-empty">No heavy rain, thunderstorms, strong wind or very hot days in the 7-day forecast.</p>
      ) : (
        <ul className="pd-notes-list">
          {days.map((day) => {
            const notes = advisories.filter((note) => note.date === day);
            const planned = activities.filter((activity) => activity.date === day);
            const worst = SEVERITY.find((kind) => notes.some((note) => note.kind === kind)) ?? notes[0].kind;
            return (
              <li key={day} className={`pd-note pd-note-${worst}`}>
                <p className="pd-note-day">{forecastDayLabel(day)}</p>
                {notes.map((note) => (
                  <div key={note.kind} className="pd-note-item">
                    <p><strong>{note.title}</strong></p>
                    <p>{note.detail}</p>
                  </div>
                ))}
                {hasSchedule && (
                  <div className="pd-note-activities">
                    {planned.length === 0 ? (
                      <p>No outdoor or critical PERT-CPM activity is planned for this day.</p>
                    ) : (
                      <>
                        <p>Activities planned this day to review:</p>
                        <ul>
                          {planned.map((activity) => (
                            <li key={activity.code} title={activity.reason}>
                              <span className="pd-note-code">{activity.code}</span> {activity.description}
                              <span className="pd-note-tags">
                                {activity.setting !== "not-set" && activity.setting !== "indoor" && <span className={`pd-tag pd-tag-${activity.setting}`}>{ACTIVITY_SETTING_LABELS[activity.setting]}</span>}
                                {activity.is_critical && <span className="pd-tag pd-tag-critical">Critical</span>}
                              </span>
                            </li>
                          ))}
                        </ul>
                      </>
                    )}
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {!hasSchedule && advisories.length > 0 && (
        <p className="pd-notes-schedule">The PERT-CPM schedule has not been set up for this project yet, so no activities are linked to these days.</p>
      )}
      {hasSchedule && activities.some((activity) => activity.setting === "likely-outdoor") && (
        <p className="pd-notes-schedule">&ldquo;Likely outdoor&rdquo; activities were recognised from their description because the PERT-CPM file gives no work setting for them.</p>
      )}
      {missing.length > 0 && (
        <div className="pd-notes-missing">
          <p>{hasSchedule ? "These notes use the weather forecast and the PERT-CPM activities. They do not consider:" : "These notes use the weather forecast only. They do not consider:"}</p>
          <ul>
            {missing.map((item) => <li key={item}>{item}</li>)}
          </ul>
        </div>
      )}
    </section>
  );
}
