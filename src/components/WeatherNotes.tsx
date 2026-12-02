import { forecastDayLabel } from "@/lib/weather";
import type { ActivityAtRisk, WeatherAdvisory } from "@/lib/weather";

// Weather Recommendations for the Site Engineer and Manager (the backend sends them only to
// admins, managers and site engineers), one card per day, with the imported PERT-CPM activities
// planned that day that are outdoor or critical. Decision support only: nothing here stops or
// reschedules work.

type Props = { advisories: WeatherAdvisory[]; activities: ActivityAtRisk[]; hasSchedule: boolean };

// The card's colour follows the day's most serious note.
const SEVERITY = ["thunderstorm", "heavy-rain", "raining-now", "strong-wind", "rain-likely", "heat"];

export default function WeatherNotes({ advisories, activities, hasSchedule }: Props) {
  const days = [...new Set(advisories.map((note) => note.date))];
  return (
    <section className="pd-card pd-notes" aria-label="Weather Recommendations">
      <h2>Weather Recommendations</h2>
      {advisories.length === 0 ? (
        <p className="pd-card-empty">
          No rain at the site now, and no thunderstorm, heavy rain (7.5 mm or more in an hour), rain likely or expected
          (10 mm or more in a day), strong wind or very hot day in the 7-day forecast.
        </p>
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
                              {activity.is_critical && (
                                <span className="pd-note-tags"><span className="pd-tag pd-tag-critical">Critical</span></span>
                              )}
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
    </section>
  );
}
