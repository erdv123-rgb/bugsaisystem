import ForecastDetails from "@/components/ForecastDetails";
import { lastUpdatedLabel } from "@/lib/weather";
import type { ProjectWeather as Weather } from "@/lib/weather";

// Current weather and the 7-day forecast at the project's stored coordinates (loaded on the
// server from the backend, which calls Open-Meteo, or MET Norway when it fails). Without coordinates, or when the weather
// service cannot be reached, nothing is invented. When only the latest refresh failed, the last
// forecast fetched is shown with the time it was fetched.
export default function ProjectWeather({ weather, location }: { weather: Weather; location: string }) {
  const lastUpdated = weather.status === "ok" && weather.stale ? lastUpdatedLabel(weather.fetched_at) : null;
  return (
    <section className="pd-card" aria-label="Weather at the project">
      <h2>Weather</h2>
      <p className="pd-card-sub">{location}</p>
      {weather.status === "ok" ? (
        <>
          {lastUpdated && <p className="pd-card-sub">{lastUpdated}</p>}
          <ForecastDetails weather={weather} />
        </>
      ) : (
        <p className="pd-card-empty">
          {weather.status === "no-coordinates"
            ? "Weather is not available: this project has no map location yet. Once its location is set on the map, the 7-day forecast appears here."
            : weather.message}
        </p>
      )}
    </section>
  );
}
