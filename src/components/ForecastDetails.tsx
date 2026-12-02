import { formatProjectDate } from "@/lib/project-home";
import { clockTime, describeWeatherCode, forecastDayLabel, timeZoneLabel, weatherIcon, withUnit } from "@/lib/weather";
import type { ProjectForecast } from "@/lib/weather";

// Current weather and the 7-day forecast from the backend (Open-Meteo or MET Norway), shown the same way
// for a project's site and for the general weather on the main dashboard. Values missing
// from the forecast are shown as "—", never filled in.
export default function ForecastDetails({ weather }: { weather: ProjectForecast }) {
  return (
    <>
      {weather.current && (
        <>
          <p className="pd-weather-now">
            <span className="pd-weather-icon" aria-hidden="true">{weatherIcon(weather.current.weather_code)}</span>
            <strong>{withUnit(weather.current.temperature, weather.units.temperature)}</strong> {describeWeatherCode(weather.current.weather_code)}
          </p>
          <dl className="pd-facts">
            {weather.current.relative_humidity !== null && <div><dt>Humidity</dt><dd>{Math.round(weather.current.relative_humidity)}%</dd></div>}
            {weather.current.precipitation !== null && <div><dt>Precipitation</dt><dd>{withUnit(weather.current.precipitation, weather.units.precipitation, 1)}</dd></div>}
            {weather.current.wind_speed !== null && <div><dt>Wind</dt><dd>{withUnit(weather.current.wind_speed, weather.units.wind_speed)}</dd></div>}
          </dl>
          <p className="pd-card-note">
            As of {formatProjectDate(weather.current.time.slice(0, 10))} {clockTime(weather.current.time.slice(11, 16))}{weather.timezone ? ` (${timeZoneLabel(weather.timezone)})` : ""}
          </p>
        </>
      )}

      <table className="pd-forecast">
        <caption>{weather.daily.length}-day forecast</caption>
        <thead>
          <tr>
            <th scope="col">Day</th>
            <th scope="col"><span className="sr-only">Conditions</span></th>
            <th scope="col">High / low</th>
            <th scope="col">Rain</th>
            <th scope="col">Wind</th>
          </tr>
        </thead>
        <tbody>
          {weather.daily.map((day) => (
            <tr key={day.date}>
              <th scope="row">{forecastDayLabel(day.date)}</th>
              <td>
                <span className="pd-weather-icon" role="img" aria-label={describeWeatherCode(day.weather_code)} title={describeWeatherCode(day.weather_code)}>{weatherIcon(day.weather_code)}</span>
              </td>
              <td>{withUnit(day.temperature_max, weather.units.temperature)} / {withUnit(day.temperature_min, weather.units.temperature)}</td>
              <td>
                {withUnit(day.precipitation_sum, weather.units.precipitation, 1)}
                {day.precipitation_probability_max !== null && <span className="pd-forecast-chance">{withUnit(day.precipitation_probability_max, weather.units.precipitation_probability)} chance</span>}
              </td>
              <td>{withUnit(day.wind_speed_max, weather.units.wind_speed)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="pd-card-note">
        A forecast, not a guarantee. Rain is the day&apos;s total; wind is the day&apos;s maximum at 10 m.{" "}
        {weather.provider === "met-norway" ? (
          <>Weather data: <a href="https://www.met.no/en" target="_blank" rel="noopener">MET Norway</a> (CC BY 4.0).</>
        ) : (
          <>Weather data by <a href="https://open-meteo.com/" target="_blank" rel="noopener">Open-Meteo.com</a> (CC BY 4.0).</>
        )}
      </p>
    </>
  );
}
