"use client";

import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import dynamic from "next/dynamic";
import ForecastDetails from "@/components/ForecastDetails";
import { requestJson } from "@/lib/api-client";
import { GENERAL_LOCATION_KEY, generalGeocodeUrl, generalWeatherUrl, parseGeneralLocation } from "@/lib/dashboard-feeds";
import type { GeneralLocation } from "@/lib/dashboard-feeds";
import type { GeocodePlace } from "@/lib/project-location";
import { parseProjectWeather, WEATHER_UNAVAILABLE } from "@/lib/weather";
import type { ProjectWeather } from "@/lib/weather";
import "@/styles/dashboards/project-detail.css";
import "@/styles/dashboards/main-dashboard.css";

// Leaflet needs the browser, so the map is never rendered on the server.
const ProjectMapCanvas = dynamic(() => import("./ProjectMapCanvas"), {
  ssr: false,
  loading: () => <div className="pd-leaflet pd-leaflet-loading">Loading map…</div>,
});

async function fetchWeather(location: GeneralLocation): Promise<ProjectWeather> {
  const response = await requestJson<unknown>(generalWeatherUrl(location), undefined, WEATHER_UNAVAILABLE);
  return response.ok ? parseProjectWeather(response.data) : { status: "unavailable", message: response.message };
}

function readSaved(): GeneralLocation | null {
  try {
    return parseGeneralLocation(window.localStorage.getItem(GENERAL_LOCATION_KEY));
  } catch {
    return null; // storage blocked (private window, previews): simply start without a location
  }
}

function save(location: GeneralLocation) {
  try {
    window.localStorage.setItem(GENERAL_LOCATION_KEY, JSON.stringify(location));
  } catch {
    // Remembering the choice is only a convenience.
  }
}

// General weather and location for the main dashboard, for a city or place the user picks.
// It works without any project and is remembered only in this browser. It is never a
// construction site: each project's weather always uses that project's own location.
export default function GeneralWeather() {
  const [location, setLocation] = useState<GeneralLocation | null>(null);
  const [weather, setWeather] = useState<ProjectWeather | null>(null);
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<GeocodePlace[] | null>(null);
  const [busy, setBusy] = useState<"" | "search" | "weather">("");
  const [error, setError] = useState("");

  useEffect(() => {
    let current = true;
    (async () => {
      const saved = readSaved();
      if (!saved) return;
      const loaded = await fetchWeather(saved);
      if (!current) return;
      setLocation(saved);
      setWeather(loaded);
    })();
    return () => {
      current = false;
    };
  }, []);

  async function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const text = query.trim();
    if (text.length < 3) return setError("Enter a city or place of at least 3 characters.");
    setBusy("search");
    setError("");
    const response = await requestJson<{ results: GeocodePlace[] }>(generalGeocodeUrl(text), undefined, "The location search failed. Please try again.");
    setBusy("");
    if (!response.ok) {
      setResults(null);
      setError(response.message);
      return;
    }
    setResults(response.data.results);
    if (response.data.results.length === 0) setError("No matching place was found. Try a different spelling or a nearby city.");
  }

  async function choose(place: GeocodePlace) {
    const chosen = { name: place.display_name, latitude: place.latitude, longitude: place.longitude };
    setBusy("weather");
    setError("");
    setResults(null);
    setLocation(chosen);
    save(chosen);
    setWeather(await fetchWeather(chosen));
    setBusy("");
  }

  return (
    <section className="pd-card md-weather" aria-label="General weather and location">
      <h2>Weather and location</h2>
      <p className="pd-card-sub">
        General weather for a city or place you choose. This is not a construction site: each project&apos;s weather uses that project&apos;s own location.
      </p>

      <form className="pd-location-search md-weather-search" onSubmit={search}>
        <label>
          City or place
          <input value={query} onChange={(event) => setQuery(event.target.value)} maxLength={300} placeholder="e.g. Tuguegarao City" disabled={busy !== ""} />
        </label>
        <button type="submit" className="pd-small-button" disabled={busy !== ""}>{busy === "search" ? "Searching…" : "Search"}</button>
      </form>
      {error && <p className="pd-location-error" role="alert">{error}</p>}
      {results && results.length > 0 && (
        <ul className="pd-location-results">
          {results.map((place) => (
            <li key={`${place.latitude},${place.longitude}`}>
              <button type="button" className="button-quiet" onClick={() => choose(place)}>{place.display_name}</button>
            </li>
          ))}
        </ul>
      )}

      {location ? (
        <div className="md-weather-body">
          <div>
            <p className="md-weather-place"><strong>{location.name}</strong></p>
            {busy === "weather" || weather === null ? (
              <p className="pd-card-note" role="status">Loading the forecast…</p>
            ) : weather.status === "ok" ? (
              <ForecastDetails weather={weather} />
            ) : (
              <p className="pd-card-empty">{weather.status === "unavailable" ? weather.message : WEATHER_UNAVAILABLE}</p>
            )}
          </div>
          <div>
            <ProjectMapCanvas saved={location} draft={null} label={location.name} />
            <p className="pd-card-note">Map and place names: © OpenStreetMap contributors.</p>
          </div>
        </div>
      ) : (
        <p className="pd-card-empty">Search for a city or place to see its current weather and 7-day forecast.</p>
      )}
    </section>
  );
}
