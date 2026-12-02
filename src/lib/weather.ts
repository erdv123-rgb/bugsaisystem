// The project's 7-day weather forecast, as returned by the backend
// (GET /api/v1/projects/{id}/weather, which calls Open-Meteo, or MET Norway when it fails, at
// the PROJECT's stored coordinates, never the user's location). No framework imports, so the labels and the
// response check are unit-tested.

export type WeatherUnits = { temperature: string; precipitation: string; precipitation_probability: string; wind_speed: string };

export type CurrentWeather = {
  time: string;
  temperature: number;
  weather_code: number | null;
  relative_humidity: number | null;
  precipitation: number | null;
  wind_speed: number | null;
};

export type DailyForecast = {
  date: string;
  weather_code: number | null;
  temperature_max: number;
  temperature_min: number;
  precipitation_sum: number | null;
  precipitation_probability_max: number | null;
  wind_speed_max: number | null;
};

export type WeatherAdvisory = { date: string; kind: string; title: string; detail: string };

/** How an activity's exposure to the weather is known: the PERT-CPM file's work setting, or its description. */
export type ActivitySetting = "outdoor" | "mixed" | "likely-outdoor" | "indoor" | "not-set";

/** An imported PERT-CPM activity planned on a day with a weather note (outdoor or critical). */
export type ActivityAtRisk = { date: string; code: string; description: string; setting: ActivitySetting; is_critical: boolean; risks: string[]; reason: string };

export const ACTIVITY_SETTING_LABELS: Record<ActivitySetting, string> = {
  outdoor: "Outdoor",
  mixed: "Partly outdoor",
  "likely-outdoor": "Likely outdoor",
  indoor: "Indoor",
  "not-set": "Setting not given",
};

export type ProjectForecast = {
  status: "ok";
  timezone: string | null;
  units: WeatherUnits;
  current: CurrentWeather | null;
  daily: DailyForecast[];
  /** null when this role is not shown weather notes. */
  advisories: WeatherAdvisory[] | null;
  /** With the notes: the activities planned on their days (empty without a schedule). */
  activities_at_risk: ActivityAtRisk[];
  /** Whether the project has an imported PERT-CPM schedule (null when this role is not shown notes). */
  has_schedule: boolean | null;
  missing_project_data: string[];
  /** When the forecast was fetched (ISO time; null for the general weather). */
  fetched_at: string | null;
  /** True when the latest refresh failed and this is the last forecast fetched. */
  stale: boolean;
  /** Who gave the forecast (credited under the table): Open-Meteo, or MET Norway when it failed. */
  provider: WeatherProvider;
};

export type WeatherProvider = "open-meteo" | "met-norway";

export type ProjectWeather = ProjectForecast | { status: "no-coordinates" } | { status: "unavailable"; message: string };

export const WEATHER_UNAVAILABLE = "The weather forecast could not be loaded right now. Please try again later.";

const WEATHER_CODES: Record<number, string> = {
  0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
  45: "Fog", 48: "Depositing rime fog",
  51: "Light drizzle", 53: "Drizzle", 55: "Dense drizzle", 56: "Light freezing drizzle", 57: "Freezing drizzle",
  61: "Slight rain", 63: "Rain", 65: "Heavy rain", 66: "Light freezing rain", 67: "Freezing rain",
  71: "Slight snow", 73: "Snow", 75: "Heavy snow", 77: "Snow grains",
  80: "Slight rain showers", 81: "Rain showers", 82: "Violent rain showers",
  85: "Slight snow showers", 86: "Heavy snow showers",
  95: "Thunderstorm", 96: "Thunderstorm with slight hail", 99: "Thunderstorm with heavy hail",
};

export function describeWeatherCode(code: unknown): string {
  return typeof code === "number" && Object.hasOwn(WEATHER_CODES, code) ? WEATHER_CODES[code] : "Unknown conditions";
}

/** A small symbol for the WMO weather code (shown beside the text label, never alone). */
export function weatherIcon(code: unknown): string {
  if (typeof code !== "number") return "·";
  if (code === 0 || code === 1) return "☀";
  if (code === 2) return "⛅";
  if (code === 3 || code === 45 || code === 48) return "☁";
  if (code >= 95) return "⛈";
  if ((code >= 71 && code <= 77) || code === 85 || code === 86) return "❄";
  if (code >= 51 && code <= 82) return "☂";
  return "·";
}

const isNumber = (value: unknown) => typeof value === "number" && Number.isFinite(value);

/** The backend's forecast, or "unavailable" when the response is not what was expected. */
export function parseProjectWeather(data: unknown): ProjectWeather {
  const body = data as (Omit<Partial<ProjectForecast>, "status"> & { status?: unknown }) | null;
  if (body?.status === "no-coordinates") return { status: "no-coordinates" };
  if (body?.status !== "ok" || !Array.isArray(body.daily) || !body.units) return { status: "unavailable", message: WEATHER_UNAVAILABLE };
  const daily = body.daily.filter((day) => typeof day?.date === "string" && isNumber(day.temperature_max) && isNumber(day.temperature_min));
  if (daily.length === 0) return { status: "unavailable", message: WEATHER_UNAVAILABLE };
  return {
    status: "ok",
    timezone: typeof body.timezone === "string" ? body.timezone : null,
    units: body.units,
    current: body.current && isNumber(body.current.temperature) ? body.current : null,
    daily,
    advisories: Array.isArray(body.advisories) ? body.advisories : null,
    activities_at_risk: Array.isArray(body.activities_at_risk) ? body.activities_at_risk.filter((item) => typeof item?.date === "string" && typeof item.code === "string") : [],
    has_schedule: typeof body.has_schedule === "boolean" ? body.has_schedule : null,
    missing_project_data: Array.isArray(body.missing_project_data) ? body.missing_project_data : [],
    fetched_at: typeof body.fetched_at === "string" && !Number.isNaN(Date.parse(body.fetched_at)) ? body.fetched_at : null,
    stale: body.stale === true,
    provider: body.provider === "met-norway" ? "met-norway" : "open-meteo",
  };
}

/** "Last updated 30 Nov 2026, 14:05" (Manila time) for a forecast's fetch time, or null. */
export function lastUpdatedLabel(fetchedAt: string | null): string | null {
  const time = fetchedAt === null ? Number.NaN : Date.parse(fetchedAt);
  if (Number.isNaN(time)) return null;
  const text = new Date(time).toLocaleString("en-GB", {
    day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Manila",
  });
  return `Last updated ${text}`;
}

/** "Sat 10 Oct" for a forecast date (YYYY-MM-DD, already in the project's time zone). */
export function forecastDayLabel(date: string): string {
  const [year, month, day] = date.split("-").map(Number);
  if (!year || !month || !day) return date;
  return new Date(Date.UTC(year, month - 1, day)).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
}

/** "22:00" as "10:00 PM"; anything else is returned unchanged. */
export function clockTime(time: string): string {
  const match = /^(\d{2}):(\d{2})$/.exec(time);
  if (!match) return time;
  const hour = Number(match[1]);
  if (hour > 23) return time;
  return `${hour % 12 || 12}:${match[2]} ${hour < 12 ? "AM" : "PM"}`;
}

/** The forecast's time zone for people: Asia/Manila is Philippine time (UTC+8, the whole country). */
export function timeZoneLabel(timezone: string): string {
  return timezone === "Asia/Manila" ? "Philippine time" : timezone;
}

/** A value with its unit, or "—" when the forecast does not include it. */
export function withUnit(value: number | null, unit: string, digits = 0): string {
  if (value === null || !Number.isFinite(value)) return "—";
  const text = digits > 0 ? value.toFixed(digits) : String(Math.round(value));
  return unit === "%" || unit.startsWith("°") ? `${text}${unit}` : `${text} ${unit}`;
}
