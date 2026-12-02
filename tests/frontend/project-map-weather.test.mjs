import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import {
  canEditProjectLocation,
  DEFAULT_MAP_VIEW,
  geocodeMessage,
  geocodeUrl,
  isValidCoordinates,
  locationUrl,
  OSM_ATTRIBUTION,
  OSM_TILE_URL,
  pickedCoordinates,
  roundCoordinates,
} from "../../src/lib/project-location.ts";
import { clockTime, describeWeatherCode, forecastDayLabel, lastUpdatedLabel, parseProjectWeather, timeZoneLabel, WEATHER_UNAVAILABLE, weatherIcon, withUnit } from "../../src/lib/weather.ts";

const source = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
const PROJECT_ID = "11111111-1111-4111-8111-111111111111";
const UNITS = { temperature: "°C", precipitation: "mm", precipitation_probability: "%", wind_speed: "km/h" };
const DAY = { date: "2026-10-10", weather_code: 61, temperature_max: 31.2, temperature_min: 24.1, precipitation_sum: 25.4, precipitation_probability_max: 90, wind_speed_max: 22 };
const BACKEND_FORECAST = {
  status: "ok", latitude: 17.6132, longitude: 121.727, timezone: "Asia/Manila", units: UNITS,
  current: { time: "2026-10-10T14:00", temperature: 30.4, weather_code: 61, relative_humidity: 74, precipitation: 0.4, wind_speed: 11.2 },
  daily: Array.from({ length: 7 }, (_, i) => ({ ...DAY, date: `2026-10-${10 + i}` })),
  advisories: [{ date: "2026-10-10", kind: "heavy-rain", title: "Heavy rain forecast (25.4 mm forecast)", detail: "Consider reviewing…" }],
  missing_project_data: ["Daily Log Book entries (OCR of the Daily Log Book is not available yet)."],
  source: "Open-Meteo.com (CC BY 4.0)",
};

describe("the current weather's time", () => {
  it("is shown on a 12-hour clock in Philippine time", () => {
    assert.equal(clockTime("22:00"), "10:00 PM");
    assert.equal(clockTime("00:15"), "12:15 AM");
    assert.equal(clockTime("12:00"), "12:00 PM");
    assert.equal(clockTime("09:30"), "9:30 AM");
    assert.equal(clockTime("bad"), "bad");
    assert.equal(timeZoneLabel("Asia/Manila"), "Philippine time");
    assert.equal(timeZoneLabel("Asia/Tokyo"), "Asia/Tokyo");
    const details = source("src/components/ForecastDetails.tsx");
    assert.match(details, /clockTime\(weather\.current\.time\.slice\(11, 16\)\)/);
    assert.doesNotMatch(details, /earlier than your clock/);
  });
});

describe("weather forecast from the backend (Open-Meteo at the project's coordinates)", () => {
  it("keeps the 7 days, units, current weather and notes the backend sent", () => {
    const weather = parseProjectWeather(BACKEND_FORECAST);
    assert.equal(weather.status, "ok");
    assert.equal(weather.daily.length, 7);
    assert.deepEqual(weather.units, UNITS);
    assert.equal(weather.current.temperature, 30.4);
    assert.equal(weather.advisories.length, 1);
    assert.equal(weather.missing_project_data.length, 1);
  });

  it("passes on 'no coordinates' and treats odd answers as unavailable, never filled in", () => {
    assert.deepEqual(parseProjectWeather({ status: "no-coordinates", daily: [] }), { status: "no-coordinates" });
    for (const odd of [null, {}, { status: "ok" }, { status: "ok", units: UNITS, daily: [] }, { status: "ok", units: UNITS, daily: [{ date: "2026-10-10" }] }, "<html>"]) {
      assert.deepEqual(parseProjectWeather(odd), { status: "unavailable", message: WEATHER_UNAVAILABLE });
    }
  });

  it("drops days without temperatures and keeps notes hidden when the backend sends none", () => {
    const weather = parseProjectWeather({ ...BACKEND_FORECAST, daily: [DAY, { ...DAY, date: "2026-10-11", temperature_max: null }], advisories: null, missing_project_data: [] });
    assert.deepEqual(weather.daily.map((day) => day.date), ["2026-10-10"]);
    assert.equal(weather.advisories, null);
  });

  it("keeps the activities planned on risky days and whether a schedule exists", () => {
    const activity = { date: "2026-10-10", code: "800", description: "Clearing and Grubbing", setting: "likely-outdoor", is_critical: true, risks: ["heavy-rain"], reason: "Likely outdoor work (from its description)…" };
    const weather = parseProjectWeather({ ...BACKEND_FORECAST, activities_at_risk: [activity, { code: 5 }], has_schedule: true });
    assert.deepEqual(weather.activities_at_risk, [activity]);
    assert.equal(weather.has_schedule, true);
    const older = parseProjectWeather(BACKEND_FORECAST);
    assert.deepEqual(older.activities_at_risk, []);
    assert.equal(older.has_schedule, null);
  });

  it("keeps when the forecast was fetched and whether it is the last one after a failed refresh", () => {
    const fresh = parseProjectWeather({ ...BACKEND_FORECAST, fetched_at: "2026-11-30T02:05:00Z", stale: false });
    assert.equal(fresh.fetched_at, "2026-11-30T02:05:00Z");
    assert.equal(fresh.stale, false);
    const stale = parseProjectWeather({ ...BACKEND_FORECAST, fetched_at: "2026-11-30T02:05:00Z", stale: true });
    assert.equal(stale.stale, true);
    // Older answers and the general weather have neither; odd values are dropped.
    const older = parseProjectWeather(BACKEND_FORECAST);
    assert.equal(older.fetched_at, null);
    assert.equal(older.stale, false);
    const odd = parseProjectWeather({ ...BACKEND_FORECAST, fetched_at: "yesterday", stale: "yes" });
    assert.equal(odd.fetched_at, null);
    assert.equal(odd.stale, false);
  });

  it("labels the fetch time in Manila time", () => {
    assert.equal(lastUpdatedLabel("2026-11-30T02:05:00Z"), "Last updated 30 Nov 2026, 10:05");
    assert.equal(lastUpdatedLabel("2026-11-30T23:30:00+00:00"), "Last updated 1 Dec 2026, 07:30");
    assert.equal(lastUpdatedLabel(null), null);
    assert.equal(lastUpdatedLabel("not a time"), null);
  });

  it("shows 'Last updated' on the project card only for a stale forecast", () => {
    const card = source("src/components/ProjectWeather.tsx");
    assert.match(card, /weather\.status === "ok" && weather\.stale \? lastUpdatedLabel\(weather\.fetched_at\) : null/);
    assert.match(card, /\{lastUpdated && <p className="pd-card-sub">\{lastUpdated\}<\/p>\}/);
  });

  it("keeps who gave the forecast and credits MET Norway when it is the provider", () => {
    assert.equal(parseProjectWeather({ ...BACKEND_FORECAST, provider: "met-norway" }).provider, "met-norway");
    // Older answers, and anything else, are Open-Meteo's.
    assert.equal(parseProjectWeather(BACKEND_FORECAST).provider, "open-meteo");
    assert.equal(parseProjectWeather({ ...BACKEND_FORECAST, provider: "elsewhere" }).provider, "open-meteo");
    const details = source("src/components/ForecastDetails.tsx");
    assert.match(details, /weather\.provider === "met-norway"/);
    assert.match(details, /Weather data: <a href="https:\/\/www\.met\.no\/en"[^>]*>MET Norway<\/a> \(CC BY 4\.0\)/);
    assert.match(details, /Weather data by <a href="https:\/\/open-meteo\.com\/"[^>]*>Open-Meteo\.com<\/a> \(CC BY 4\.0\)/);
  });

  it("waits longer than the backend's requests (two 8 s Open-Meteo requests, 1 s pause, one 8 s MET Norway request)", () => {
    assert.match(source("src/lib/projects.ts"), /\/weather`, \{\}, \{ timeoutMs: 30_000 \}\)/);
    assert.match(source("src/app/api/weather/route.ts"), /\{ timeoutMs: 30_000 \}\)/);
  });

  it("labels days, units and conditions", () => {
    assert.equal(forecastDayLabel("2026-10-10"), "Sat 10 Oct");
    assert.equal(withUnit(31.2, "°C"), "31°C");
    assert.equal(withUnit(25.44, "mm", 1), "25.4 mm");
    assert.equal(withUnit(90, "%"), "90%");
    assert.equal(withUnit(null, "km/h"), "—");
    assert.equal(describeWeatherCode(95), "Thunderstorm");
    assert.equal(describeWeatherCode(1234), "Unknown conditions");
    assert.equal(weatherIcon(0), "☀");
    assert.equal(weatherIcon(63), "☂");
    assert.equal(weatherIcon(95), "⛈");
  });

  it("is loaded from the backend only when the project has coordinates", () => {
    const loader = source("src/lib/projects.ts");
    assert.match(loader, /if \(!hasCoordinates\) return \{ status: "no-coordinates" \};/);
    assert.match(loader, /proxyToBackend\(`\/api\/v1\/projects\/\$\{projectId\}\/weather`/);
    // No component calls a weather service directly; the backend does.
    for (const file of ["src/components/ProjectWeather.tsx", "src/components/ForecastDetails.tsx", "src/components/GeneralWeather.tsx", "src/app/dashboard/projects/[projectId]/page.tsx", "src/lib/weather.ts"]) {
      assert.doesNotMatch(source(file), /api\.open-meteo\.com/, file);
    }
  });

  it("shows the forecast table, units and Open-Meteo attribution, and honest empty states", () => {
    // The forecast itself is shared by the project page and the dashboard's general weather.
    const forecast = source("src/components/ForecastDetails.tsx");
    assert.match(forecast, /<table className="pd-forecast">/);
    assert.match(forecast, /day\.precipitation_probability_max !== null/);
    assert.match(forecast, /Weather data by <a href="https:\/\/open-meteo\.com\/"/);
    assert.match(forecast, /A forecast, not a guarantee\./);
    const card = source("src/components/ProjectWeather.tsx");
    assert.match(card, /<ForecastDetails weather=\{weather\} \/>/);
    assert.match(card, /this project has no map location yet/);
  });

  it("shows the Weather Recommendations card, without the subtitle or the unused-data list", () => {
    const notes = source("src/components/WeatherNotes.tsx");
    assert.match(notes, /<h2>Weather Recommendations<\/h2>/);
    assert.doesNotMatch(notes, /pd-card-sub|They do not consider:/);
    assert.match(source("src/app/dashboard/projects/[projectId]/page.tsx"), /weather\.status === "ok" && weather\.advisories !== null && \(/);
  });
});

describe("weather risk linked to activities (Stage 5)", () => {
  const notes = source("src/components/WeatherNotes.tsx");

  it("lists the outdoor or critical activities planned on each day with a note", () => {
    assert.match(notes, /const planned = activities\.filter\(\(activity\) => activity\.date === day\)/);
    assert.match(notes, /Activities planned this day to review:/);
    assert.match(notes, /No outdoor or critical PERT-CPM activity is planned for this day\./);
    assert.match(notes, /pd-tag-critical">Critical</);
    assert.match(source("src/app/dashboard/projects/[projectId]/page.tsx"), /activities=\{weather\.activities_at_risk\} hasSchedule=\{weather\.has_schedule === true\}/);
  });

  it("says when there is no schedule, and shows no work-setting tags (such as Likely outdoor)", () => {
    assert.match(notes, /The PERT-CPM schedule has not been set up for this project yet, so no activities are linked to these days\./);
    assert.doesNotMatch(notes, /ACTIVITY_SETTING_LABELS|Likely outdoor|likely-outdoor/);
  });
});

describe("project location map (OpenStreetMap + Leaflet)", () => {
  it("uses the standard OSM tiles with the required attribution", () => {
    assert.equal(OSM_TILE_URL, "https://tile.openstreetmap.org/{z}/{x}/{y}.png");
    assert.match(OSM_ATTRIBUTION, /OpenStreetMap<\/a> contributors/);
    const canvas = source("src/components/ProjectMapCanvas.tsx");
    assert.match(canvas, /<TileLayer url=\{OSM_TILE_URL\} attribution=\{OSM_ATTRIBUTION\}/);
    assert.match(canvas, /import "leaflet\/dist\/leaflet\.css";/);
  });

  it("renders Leaflet in the browser only", () => {
    const location = source("src/components/ProjectLocation.tsx");
    assert.match(location, /^"use client";/);
    assert.match(location, /dynamic\(\(\) => import\("\.\/ProjectMapCanvas"\), \{\s*ssr: false,/);
    assert.match(source("src/components/ProjectMapCanvas.tsx"), /^"use client";/);
  });

  it("offers location editing to managers only (the backend checks again)", () => {
    assert.equal(canEditProjectLocation("manager"), true);
    for (const role of ["admin", "contractor", "site_engineer", "pending"]) assert.equal(canEditProjectLocation(role), false, role);
    assert.match(source("src/components/ProjectLocation.tsx"), /" A manager can set it\."/);
  });

  it("accepts only real coordinates and rounds them like the backend", () => {
    assert.equal(isValidCoordinates({ latitude: 17.6, longitude: 121.7 }), true);
    for (const bad of [null, { latitude: 91, longitude: 0 }, { latitude: 0, longitude: 181 }, { latitude: Number.NaN, longitude: 0 }, { latitude: "17", longitude: 121 }]) {
      assert.equal(isValidCoordinates(bad), false);
    }
    assert.deepEqual(roundCoordinates({ latitude: 17.61312345678, longitude: 121.72698765432 }), { latitude: 17.613123, longitude: 121.726988 });
    assert.deepEqual(pickedCoordinates(17.6131, 121.7269 + 360), { latitude: 17.6131, longitude: 121.7269 });
    assert.equal(pickedCoordinates(95, 121), null);
  });

  it("explains search results and never saves a suggestion automatically", () => {
    assert.match(geocodeMessage([]), /No matching place was found.*Click the map/);
    assert.match(geocodeMessage([{ display_name: "A", latitude: 1, longitude: 1 }]), /then save/);
    assert.match(geocodeMessage([{ display_name: "A", latitude: 1, longitude: 1 }, { display_name: "B", latitude: 2, longitude: 2 }]), /Several places match/);
    const location = source("src/components/ProjectLocation.tsx");
    // The only write is the Save button's PATCH.
    assert.equal((location.match(/method: "PATCH"/g) ?? []).length, 1);
    assert.match(location, /async function save\(\) \{\s*if \(!draft\) return;/);
  });

  it("opens with no marker when the project has no coordinates", () => {
    assert.deepEqual(DEFAULT_MAP_VIEW.center, { latitude: 12.8797, longitude: 121.774 });
    const canvas = source("src/components/ProjectMapCanvas.tsx");
    assert.match(canvas, /\{saved && \(/);
    assert.match(canvas, /\{draft && \(/);
    assert.match(source("src/components/ProjectLocation.tsx"), /No map location has been set for this project yet\./);
  });

  it("goes through this app's server routes, which forward only valid project IDs", () => {
    assert.equal(locationUrl(PROJECT_ID), `/api/projects/${PROJECT_ID}/location`);
    assert.equal(geocodeUrl(PROJECT_ID, "Carig Sur, Tuguegarao"), `/api/projects/${PROJECT_ID}/geocode?q=Carig+Sur%2C+Tuguegarao`);
    const save = source("src/app/api/projects/[projectId]/location/route.ts");
    assert.match(save, /if \(!isUuid\(projectId\)\)/);
    assert.match(save, /proxyToBackend\(`\/api\/v1\/projects\/\$\{projectId\}\/location`, \{\s*method: "PATCH"/);
    const search = source("src/app/api/projects/[projectId]/geocode/route.ts");
    assert.match(search, /if \(!isUuid\(projectId\)\)/);
    assert.match(search, /proxyToBackend\(`\/api\/v1\/projects\/\$\{projectId\}\/geocode\$\{search\}`/);
    assert.doesNotMatch(source("src/components/ProjectLocation.tsx"), /nominatim\.openstreetmap\.org/);
  });

  it("keeps Leaflet's layers below the sticky site header", () => {
    assert.match(source("src/styles/dashboards/project-detail.css"), /\.pd-leaflet \{[^}]*isolation: isolate;[^}]*z-index: 0;/);
  });
});
