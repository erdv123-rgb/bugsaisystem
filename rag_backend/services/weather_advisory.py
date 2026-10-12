"""Weather notes for the Site Engineer and Manager, derived only from the forecast.

These are decision support, not instructions: a forecast is not a guarantee, and nothing
here stops, reschedules or changes any construction activity. The rules use the forecast
values alone. Project activities, schedules, progress and Daily Log Book data are not
available as structured data yet (the PERT-CPM is stored as the original file only), so
no note mentions a specific activity; MISSING_PROJECT_DATA says what is not considered.
"""

from dataclasses import dataclass

from rag_backend.services.project_context import MISSING_DATA
from rag_backend.services.weather_service import DailyForecast

# Thresholds (forecast daily values).
RAIN_PROBABILITY_PERCENT = 70  # rain likely
HEAVY_RAIN_MM = 20.0  # a wet day for outdoor work
STRONG_WIND_KMH = 40.0  # check crane, lifting and work-at-height limits
HOT_DAY_C = 35.0  # heat stress and fresh concrete
THUNDERSTORM_CODES = frozenset({95, 96, 99})

# These notes use the forecast only, so they never consider the project's construction data
# (the AI recommendations use whatever of it is stored).
MISSING_PROJECT_DATA: tuple[str, ...] = tuple(item.label for item in MISSING_DATA)


@dataclass(frozen=True)
class WeatherAdvisory:
    date: str
    kind: str  # "thunderstorm" | "heavy-rain" | "rain-likely" | "strong-wind" | "heat"
    title: str
    detail: str


def _rain_amount(day: DailyForecast) -> str:
    return f" ({day.precipitation_sum:g} mm forecast)" if day.precipitation_sum is not None else ""


def weather_advisories(days: list[DailyForecast]) -> list[WeatherAdvisory]:
    """At most one rain/storm note and one note each for wind and heat per day."""
    notes: list[WeatherAdvisory] = []
    for day in days:
        rain = day.precipitation_sum or 0.0
        chance = day.precipitation_probability_max
        if day.weather_code in THUNDERSTORM_CODES:
            notes.append(WeatherAdvisory(
                day.date, "thunderstorm", "Thunderstorm forecast",
                "Consider reviewing outdoor work, work at height, crane use and electrical work for this day, "
                "and keep materials and open excavations protected.",
            ))
        elif rain >= HEAVY_RAIN_MM:
            notes.append(WeatherAdvisory(
                day.date, "heavy-rain", f"Heavy rain forecast{_rain_amount(day)}",
                "Consider reviewing concrete pouring, earthworks and other outdoor work, "
                "and whether suitable indoor tasks can be done instead.",
            ))
        elif chance is not None and chance >= RAIN_PROBABILITY_PERCENT:
            notes.append(WeatherAdvisory(
                day.date, "rain-likely", f"Rain likely ({chance:g}% chance){_rain_amount(day)}",
                "Consider preparing covers for materials and fresh concrete, and planning indoor tasks as an alternative.",
            ))
        if day.wind_speed_max is not None and day.wind_speed_max >= STRONG_WIND_KMH:
            notes.append(WeatherAdvisory(
                day.date, "strong-wind", f"Strong wind forecast (up to {day.wind_speed_max:g} km/h)",
                "Consider checking crane and lifting limits, scaffolding and loose materials.",
            ))
        if day.temperature_max >= HOT_DAY_C:
            notes.append(WeatherAdvisory(
                day.date, "heat", f"Hot day forecast (up to {day.temperature_max:g} °C)",
                "Consider rest and water breaks for workers and curing measures for fresh concrete.",
            ))
    return notes
