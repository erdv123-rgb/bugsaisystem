"""Current-condition alerts for the main dashboard: slippage and severe weather.

Unlike the PERT-CPM alerts (stored rows in manager_alerts), these are worked out on each load
of the Alerts and never stored: they show the projects' situation now. The contractors'
Notifications stay the history of status changes.

Slippage uses the progress card's own calculation (services/progress.py) and thresholds:
behind at -5 or worse, critical at -15 or worse.

Severe weather uses the project's 7-day Open-Meteo forecast (daily values). Thresholds follow
PAGASA's categories:
- Typhoon / storm, when any of:
  - sustained wind (wind_speed_10m_max) >= 62 km/h: gale force, PAGASA Wind Signal No. 2;
  - gusts (wind_gusts_10m_max) >= 89 km/h: storm force;
  - rain (precipitation_sum) >= 50 mm in the day: PAGASA's "heavy" daily rainfall;
  - a thunderstorm (weather codes 95, 96, 99) with >= 20 mm of rain or gusts >= 62 km/h
    (a thunderstorm alone is an almost daily afternoon event in the wet season).
- Extreme heat: the "feels like" high (apparent_temperature_max) >= 42 °C, the start of
  PAGASA's heat index "Danger" level; when the forecast has no feels-like value, the actual
  high >= 38 °C. Open-Meteo's apparent temperature is computed differently from PAGASA's heat
  index, so it is labelled "feels like", never as PAGASA's figure.
The milder Weather Recommendations notes (services/weather_advisory.py) are unchanged.
"""

from dataclasses import dataclass

from rag_backend.services.progress import ProjectProgress
from rag_backend.services.weather_advisory import THUNDERSTORM_CODES, WeatherAdvisory
from rag_backend.services.weather_service import DailyForecast

STORM_WIND_KMH = 62.0
STORM_GUST_KMH = 89.0
STORM_RAIN_MM = 50.0
THUNDERSTORM_RAIN_MM = 20.0
THUNDERSTORM_GUST_KMH = 62.0
EXTREME_HEAT_FEELS_LIKE_C = 42.0
EXTREME_HEAT_TEMPERATURE_C = 38.0  # only when the forecast has no feels-like value

SLIPPAGE_ALERT_KINDS = {"behind": "slippage_behind", "critical": "slippage_critical"}
SLIPPAGE_TITLES = {"slippage_behind": "Behind schedule", "slippage_critical": "Critically behind schedule"}
STORM_TITLE = "Typhoon / storm conditions forecast"
HEAT_TITLE = "Extreme heat forecast"


def slippage_alert_kind(progress: ProjectProgress | None) -> str | None:
    """"slippage_behind" or "slippage_critical" from the progress card's status; None otherwise."""
    return SLIPPAGE_ALERT_KINDS.get(progress.status) if progress is not None else None


@dataclass(frozen=True)
class SevereWeather:
    date: str
    kind: str  # "weather_storm" | "weather_heat"
    title: str
    conditions: tuple[str, ...]  # what was forecast, e.g. "Gusts up to 95 km/h"

    def as_note(self) -> WeatherAdvisory:
        """The same shape as a Weather Recommendations note, for activities_at_risk."""
        return WeatherAdvisory(self.date, self.kind, self.title, "; ".join(self.conditions))


def _kmh(value: float) -> str:
    return f"{value:g} km/h"


def storm_conditions(day: DailyForecast) -> tuple[str, ...]:
    """The storm conditions forecast for the day (empty when none reaches a threshold)."""
    wind, gusts, rain = day.wind_speed_max, day.wind_gusts_max, day.precipitation_sum
    found: list[str] = []
    if wind is not None and wind >= STORM_WIND_KMH:
        found.append(f"Sustained winds up to {_kmh(wind)}")
    if gusts is not None and gusts >= STORM_GUST_KMH:
        found.append(f"Gusts up to {_kmh(gusts)}")
    if rain is not None and rain >= STORM_RAIN_MM:
        found.append(f"Very heavy rain ({rain:g} mm forecast)")
    if day.weather_code in THUNDERSTORM_CODES:
        heavy_rain = rain is not None and rain >= THUNDERSTORM_RAIN_MM
        strong_gusts = gusts is not None and gusts >= THUNDERSTORM_GUST_KMH
        if heavy_rain or strong_gusts:
            # Values already listed above are not repeated.
            with_what = [
                f"{rain:g} mm of rain" if heavy_rain and rain < STORM_RAIN_MM else None,
                f"gusts up to {_kmh(gusts)}" if strong_gusts and gusts < STORM_GUST_KMH else None,
            ]
            parts = [part for part in with_what if part]
            found.append(f"Thunderstorm with {' and '.join(parts)}" if parts else "Thunderstorm")
    return tuple(found)


def heat_conditions(day: DailyForecast) -> tuple[str, ...]:
    """The extreme heat forecast for the day (empty when below the threshold)."""
    feels_like = day.apparent_temperature_max
    if feels_like is not None:
        if feels_like >= EXTREME_HEAT_FEELS_LIKE_C:
            return (f"Feels like up to {feels_like:g} °C (heat index); high of {day.temperature_max:g} °C",)
        return ()
    if day.temperature_max >= EXTREME_HEAT_TEMPERATURE_C:
        return (f"High of {day.temperature_max:g} °C (no feels-like value in the forecast)",)
    return ()


def severe_weather(days: list[DailyForecast]) -> list[SevereWeather]:
    """At most one storm and one heat alert per forecast day, in date order."""
    found: list[SevereWeather] = []
    for day in days:
        storm = storm_conditions(day)
        if storm:
            found.append(SevereWeather(day.date, "weather_storm", STORM_TITLE, storm))
        heat = heat_conditions(day)
        if heat:
            found.append(SevereWeather(day.date, "weather_heat", HEAT_TITLE, heat))
    return found
