"""Weather notes for the Site Engineer and Manager, and the activities they concern.

These are decision support, not instructions: a forecast is not a guarantee, and nothing
here stops, reschedules or changes any construction activity. The notes themselves use the
forecast values alone. activities_at_risk then lists, for each day with a note, the project's
imported PERT-CPM activities planned for that day that are outdoor (or mixed) or critical.
An activity's work setting comes from its PERT-CPM file when the file has one; otherwise
outdoor work is recognised from words in its description and marked as such, never stated
as fact. Activities already complete are left out. missing_project_data says what the notes
do not consider. The at-risk list is shown on the project page with the weather notes (and
with the dashboard's severe-weather alerts); no memorandum uses it. The Daily Weather Report
memo uses the Open-Meteo forecast instead, as facts F1-F3 built in routes.py (_memo_forecast)
and daily_memos.py (memo_facts).
"""

import re
from dataclasses import dataclass
from datetime import date

from rag_backend.services.project_context import MISSING_DATA
from rag_backend.services.weather_service import CurrentWeather, DailyForecast

# Thresholds (forecast daily values, except the hourly heavy-rain rule).
RAIN_PROBABILITY_PERCENT = 70  # rain likely
# Heavy rain follows PAGASA's hourly rainfall classification: 7.5 mm or more in one hour, in any
# working hour 07:00-17:00 Asia/Manila. The daily total is used only when the forecast has no
# hourly value for some working hour of the day.
HEAVY_RAIN_MM_PER_HOUR = 7.5
HEAVY_RAIN_TITLE = "Heavy rain (PAGASA: 7.5 mm or more in an hour)"
HEAVY_RAIN_MM = 20.0  # fallback: a wet day for outdoor work (daily total)
# Rain expected: when the forecast gives no chance of rain (MET Norway at this site), a day whose
# total is 10 mm or more gets the "rain-likely" note instead.
RAIN_EXPECTED_MM = 10.0
# WMO codes of rain falling now (drizzle, rain, freezing rain, showers, thunderstorms).
RAIN_CODES = frozenset({51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 99})
STRONG_WIND_KMH = 40.0  # check crane, lifting and work-at-height limits
HOT_DAY_C = 35.0  # heat stress and fresh concrete
THUNDERSTORM_CODES = frozenset({95, 96, 99})

# The notes use the forecast, and activities_at_risk the imported PERT-CPM activities; the rest of
# the project's construction data is not considered (the memoranda use the project records instead).
MISSING_PROJECT_DATA: tuple[str, ...] = tuple(item.label for item in MISSING_DATA)
ACTIVITIES_LABEL = next(item.label for item in MISSING_DATA if item.key == "pert_cpm_activities")


def missing_project_data(has_activities: bool) -> list[str]:
    """What the weather notes do not consider: the PERT-CPM activities only until a schedule is imported."""
    return [label for label in MISSING_PROJECT_DATA if not (has_activities and label == ACTIVITIES_LABEL)]

@dataclass(frozen=True)
class WeatherAdvisory:
    date: str
    kind: str  # "raining-now" | "thunderstorm" | "heavy-rain" | "rain-likely" | "strong-wind" | "heat"
    title: str
    detail: str


def _rain_amount(day: DailyForecast) -> str:
    return f" ({day.precipitation_sum:g} mm forecast)" if day.precipitation_sum is not None else ""


HEAVY_RAIN_DETAIL = (
    "Consider reviewing concrete pouring, earthworks and other outdoor work, "
    "and whether suitable indoor tasks can be done instead."
)
RAIN_LIKELY_DETAIL = "Consider preparing covers for materials and fresh concrete, and planning indoor tasks as an alternative."


def raining_now(current: CurrentWeather | None) -> WeatherAdvisory | None:
    """The "Raining now" note when the current weather is rain (its code, or any precipitation).
    The caller leaves it out when the forecast is an old one kept after a failed refresh."""
    if current is None:
        return None
    mm = current.precipitation
    if current.weather_code not in RAIN_CODES and not (mm is not None and mm > 0):
        return None
    amount = f" ({mm:g} mm)" if mm else ""
    return WeatherAdvisory(
        current.time[:10], "raining-now", f"Raining now{amount}",
        "Consider covering materials and fresh concrete, and checking whether outdoor work, "
        "work at height and electrical work can continue safely.",
    )


def _heavy_rain(day: DailyForecast) -> WeatherAdvisory | None:
    """The heavy-rain note: any working hour (07:00-17:00 Manila) with >= 7.5 mm; when some
    working hour has no hourly value, a daily total >= 20 mm instead."""
    wettest = day.work_hours_max_precipitation
    if wettest is not None and wettest >= HEAVY_RAIN_MM_PER_HOUR:
        return WeatherAdvisory(
            day.date, "heavy-rain", HEAVY_RAIN_TITLE,
            f"{HEAVY_RAIN_DETAIL} Wettest working hour (07:00-17:00): {wettest:g} mm forecast.",
        )
    if not day.work_hours_complete and (day.precipitation_sum or 0.0) >= HEAVY_RAIN_MM:
        # No hourly forecast to classify: the daily total, and the title says so.
        return WeatherAdvisory(
            day.date, "heavy-rain", f"Heavy rain forecast{_rain_amount(day)}",
            f"{HEAVY_RAIN_DETAIL} No hourly forecast was available, so the day's total was used.",
        )
    return None


def weather_advisories(days: list[DailyForecast]) -> list[WeatherAdvisory]:
    """At most one rain/storm note and one note each for wind and heat per day."""
    notes: list[WeatherAdvisory] = []
    for day in days:
        chance = day.precipitation_probability_max
        heavy_rain = _heavy_rain(day)
        if day.weather_code in THUNDERSTORM_CODES:
            notes.append(WeatherAdvisory(
                day.date, "thunderstorm", "Thunderstorm forecast",
                "Consider reviewing outdoor work, work at height, crane use and electrical work for this day, "
                "and keep materials and open excavations protected.",
            ))
        elif heavy_rain is not None:
            notes.append(heavy_rain)
        elif chance is not None and chance >= RAIN_PROBABILITY_PERCENT:
            notes.append(WeatherAdvisory(
                day.date, "rain-likely", f"Rain likely ({chance:g}% chance){_rain_amount(day)}",
                RAIN_LIKELY_DETAIL,
            ))
        elif chance is None and (day.precipitation_sum or 0.0) >= RAIN_EXPECTED_MM:
            # No chance of rain in the forecast: the day's total is used.
            notes.append(WeatherAdvisory(
                day.date, "rain-likely", f"Rain expected{_rain_amount(day)}",
                f"{RAIN_LIKELY_DETAIL} The forecast gives no chance of rain, so the day's total "
                f"({RAIN_EXPECTED_MM:g} mm or more) was used.",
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


# Words of PERT-CPM item descriptions for work done in the open (Philippine DPWH-style item
# names). Used only when the activity's file gives no work setting, and shown as "likely outdoor".
OUTDOOR_WORDS = re.compile(
    r"\b(clearing|grubbing|excavat\w*|earthworks?|embankment|backfill\w*|gravel|aggregate|grading|compaction|"
    r"concret\w*|formworks?|reinforc\w*|rebars?|footings?|foundations?|columns?|beams?|slabs?|"
    r"roof\w*|gutters?|fasciae?|flashing|fenc\w*|gates?|paving|pavements?|road\w*|sidewalks?|curbs?|"
    r"drainage|canals?|culverts?|catch basins?|septic|cisterns?|water tanks?|landscap\w*|trees|softscape|hardscape|"
    r"demoli\w*|removal of structures|scaffold\w*|exterior|facade|cladding|site development|steel structures?|"
    r"metal structures?|structural steel|waterproof\w*|perimeter|billboard|transformers?|power ?house|pump ?house)\b",
    re.IGNORECASE,
)
# Items that are not site work even when they name outdoor things (e.g. "Rental of Steel Formworks
# and Steel Scaffoldings", permits): never "likely outdoor".
NOT_SITE_WORK = re.compile(r"\b(rental|permits?|licen[cs]es?|insurance|mobili[sz]ation)\b", re.IGNORECASE)


@dataclass(frozen=True)
class ScheduledActivity:
    """What activities_at_risk needs of one imported PERT-CPM activity."""

    code: str
    description: str
    planned_start: date
    planned_finish: date
    work_setting: str | None  # "outdoor" | "indoor" | "mixed" from the file, or None
    is_critical: bool
    complete: bool  # 100% actual progress (verified logbooks)


@dataclass(frozen=True)
class ActivityAtRisk:
    date: str
    code: str
    description: str
    setting: str  # "outdoor" | "mixed" | "likely-outdoor" | "indoor" | "not-set"
    is_critical: bool
    risks: tuple[str, ...]  # the kinds of that day's notes
    reason: str


def work_setting(activity: ScheduledActivity) -> str:
    """The file's work setting, else "likely-outdoor" from the description, else "not-set"."""
    if activity.work_setting:
        return activity.work_setting
    outdoor = OUTDOOR_WORDS.search(activity.description) and not NOT_SITE_WORK.search(activity.description)
    return "likely-outdoor" if outdoor else "not-set"


SETTING_PHRASES = {"outdoor": "Outdoor work", "mixed": "Partly outdoor work", "likely-outdoor": "Likely outdoor work (from its description)"}


def activities_at_risk(notes: list[WeatherAdvisory], activities: list[ScheduledActivity]) -> list[ActivityAtRisk]:
    """For each day with a weather note, the activities planned that day (between their planned start
    and finish) that are outdoor, mixed or likely outdoor, or critical. Complete activities are left out.
    Ordered by day, then critical first, then the schedule's order."""
    kinds_by_day: dict[str, list[str]] = {}
    titles_by_day: dict[str, list[str]] = {}
    for note in notes:
        kinds_by_day.setdefault(note.date, []).append(note.kind)
        titles_by_day.setdefault(note.date, []).append(note.title[0].lower() + note.title[1:])
    flagged: list[ActivityAtRisk] = []
    for day, kinds in kinds_by_day.items():
        try:
            when = date.fromisoformat(day)
        except ValueError:
            continue
        found: list[ActivityAtRisk] = []
        for activity in activities:
            if activity.complete or not (activity.planned_start <= when <= activity.planned_finish):
                continue
            setting = work_setting(activity)
            exposed = setting in SETTING_PHRASES
            if not exposed and not activity.is_critical:
                continue
            parts = [SETTING_PHRASES[setting]] if exposed else []
            if activity.is_critical:
                parts.append("on the critical path, so a lost day can delay the project's finish")
            reason = f"{'; '.join(parts)}. Planned for this day; {' and '.join(titles_by_day[day])}."
            found.append(ActivityAtRisk(day, activity.code, activity.description, setting, activity.is_critical, tuple(kinds), reason[0].upper() + reason[1:]))
        flagged.extend(sorted(found, key=lambda item: not item.is_critical))
    return flagged
