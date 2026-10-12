import { forecastDayLabel } from "@/lib/weather";
import type { WeatherAdvisory } from "@/lib/weather";

// Weather notes for the Site Engineer and Manager (the backend sends them only to admins,
// managers and site engineers). Decision support from the forecast only: nothing here
// stops or reschedules work, and project data that is not available yet is listed instead
// of being guessed.
export default function WeatherNotes({ advisories, missing }: { advisories: WeatherAdvisory[]; missing: string[] }) {
  return (
    <section className="pd-card pd-notes" aria-label="Weather notes for site planning">
      <h2>Weather notes for site planning</h2>
      <p className="pd-card-sub">Decision support for the Site Engineer and Manager. A forecast is not a guarantee, and no activity is stopped or rescheduled automatically.</p>
      {advisories.length === 0 ? (
        <p className="pd-card-empty">No heavy rain, thunderstorms, strong wind or very hot days in the 7-day forecast.</p>
      ) : (
        <ul className="pd-notes-list">
          {advisories.map((note) => (
            <li key={`${note.date}-${note.kind}`} className={`pd-note pd-note-${note.kind}`}>
              <p><strong>{forecastDayLabel(note.date)} · {note.title}</strong></p>
              <p>{note.detail}</p>
            </li>
          ))}
        </ul>
      )}
      {missing.length > 0 && (
        <div className="pd-notes-missing">
          <p>These notes use the weather forecast only. They do not consider:</p>
          <ul>
            {missing.map((item) => <li key={item}>{item}</li>)}
          </ul>
        </div>
      )}
    </section>
  );
}
