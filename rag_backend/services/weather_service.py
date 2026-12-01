"""7-day weather forecast for a PROJECT's stored coordinates (Open-Meteo, MET Norway fallback).

Open-Meteo needs no API key for non-commercial use (limits: 600 calls a minute, 10,000 a day),
but the limit is per IP address: on a shared cloud IP (Render's free tier) other apps can use
it up, and Open-Meteo answers 429 "Daily API request limit exceeded" for the rest of the day.
So when Open-Meteo fails, the forecast is taken from MET Norway's Locationforecast 2.0
(api.met.no, no key; its terms ask for a User-Agent that identifies the app). Both are licensed
CC BY 4.0, so the page credits the provider of the forecast shown.

Places are keyed by latitude/longitude rounded to 2 decimals (about 1 km), so projects at the
same site share one forecast. Flow for one place:
1. a forecast fetched less than the max age ago (WEATHER_CACHE_MINUTES for the project page,
   WEATHER_ALERT_CACHE_MINUTES for the dashboard Alerts; 60 by default) is returned without an
   external call, from memory or from the weather_cache table (which survives restarts);
2. otherwise Open-Meteo is called; a timeout, connection error or 5xx is retried once after
   RETRY_DELAY_SECONDS. A 429 is not retried: Open-Meteo is skipped for
   OPEN_METEO_COOLDOWN_SECONDS (1 hour) and MET Norway is called directly in that time;
3. if Open-Meteo fails, MET Norway is called once;
4. a forecast from either is normalized to the same Forecast, saved to memory and the table;
5. if both fail, the project page and the Alerts may show the last forecast saved for the place
   when it is at most STALE_MAX_SECONDS (24 hours) old, marked stale with the time it was
   fetched; otherwise the forecast is unavailable (503).
Each place has its own lock (a burst of loads for one place makes one call) and at most
MAX_CONCURRENT_FETCHES fetches run at once. Nothing is invented: an invalid or failed response
is reported as unavailable. The cause of every failed request is logged at WARNING (status code
and the start of the body, or the httpx error); cache hits are logged at DEBUG.
"""

import asyncio
import logging
import math
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Protocol

import httpx

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
# "complete" (not "compact") also has the gusts and the chance of rain where the model gives them.
MET_NORWAY_URL = "https://api.met.no/weatherapi/locationforecast/2.0/complete"
MET_NORWAY_USER_AGENT = "BugsAI/1.0 https://github.com/erdv123-rgb/bugsaisystem"
OPEN_METEO = "open-meteo"
MET_NORWAY = "met-norway"
PROVIDERS = (OPEN_METEO, MET_NORWAY)
OPEN_METEO_COOLDOWN_SECONDS = 3600.0  # after a 429, Open-Meteo is skipped for this long
STALE_MAX_SECONDS = 24 * 3600.0  # the oldest forecast shown when both providers fail
FORECAST_DAYS = 7
CURRENT_FIELDS = ("temperature_2m", "relative_humidity_2m", "precipitation", "weather_code", "wind_speed_10m")
DAILY_FIELDS = (
    "weather_code",
    "temperature_2m_max",
    "temperature_2m_min",
    "precipitation_sum",
    "precipitation_probability_max",
    "wind_speed_10m_max",
    # For the severe-weather alerts: the day's strongest gust and "feels like" high (Open-Meteo's
    # apparent temperature, from temperature, humidity, wind and sun).
    "wind_gusts_10m_max",
    "apparent_temperature_max",
)
# For the "Heavy rain" weather note (PAGASA's hourly rainfall classification). Open-Meteo's hourly
# precipitation is the total of the PRECEDING hour, so the hour 07:00-08:00 is the value at 08:00.
HOURLY_FIELDS = ("precipitation",)
# The working hours 07:00-17:00 Asia/Manila (as in progress.WORK_HOUR_SLOTS): the hours starting
# 07:00 to 16:00, i.e. the hourly values stamped 08:00 to 17:00.
WORK_HOUR_STARTS = tuple(range(7, 17))
MANILA_UTC_OFFSET_SECONDS = 8 * 3600
MANILA = timezone(timedelta(seconds=MANILA_UTC_OFFSET_SECONDS))
_MAX_CACHED_LOCATIONS = 256
MAX_CONCURRENT_FETCHES = 4
# One request is at most TIMEOUT_SECONDS. The worst case is Open-Meteo, its retry and MET Norway:
# 3 x 8 + 1 = 25 s, below the Next.js timeout in loadProjectWeather (src/lib/projects.ts, 30 s).
TIMEOUT_SECONDS = 8.0
RETRY_DELAY_SECONDS = 1.0
_LOGGED_BODY_CHARS = 300

logger = logging.getLogger(__name__)


class WeatherUnavailableError(RuntimeError):
    """The forecast could not be loaded (network error, timeout or invalid response)."""


@dataclass(frozen=True)
class CurrentWeather:
    time: str
    temperature: float
    weather_code: int | None
    relative_humidity: float | None
    precipitation: float | None
    wind_speed: float | None


@dataclass(frozen=True)
class DailyForecast:
    date: str
    weather_code: int | None
    temperature_max: float
    temperature_min: float
    precipitation_sum: float | None
    precipitation_probability_max: float | None
    wind_speed_max: float | None
    wind_gusts_max: float | None = None
    apparent_temperature_max: float | None = None
    # The wettest forecast hour of the working hours 07:00-17:00 Asia/Manila (mm in that hour),
    # None when the forecast has no hourly value for any of them; work_hours_complete is True only
    # when all ten working hours have a value.
    work_hours_max_precipitation: float | None = None
    work_hours_complete: bool = False


@dataclass(frozen=True)
class Forecast:
    timezone: str
    units: dict[str, str]
    current: CurrentWeather | None
    daily: list[DailyForecast]


@dataclass(frozen=True)
class CachedForecast:
    """A forecast with the time it was fetched and who gave it (OPEN_METEO or MET_NORWAY); stale
    when the latest fetch failed and an older forecast is used instead."""

    forecast: Forecast
    fetched_at: datetime
    stale: bool = False
    provider: str = OPEN_METEO


class WeatherStore(Protocol):
    """Where forecasts are kept across restarts (services/weather_cache.py: the weather_cache
    table). key is location_key(); failures are the store's own to log, never raised."""

    async def load(self, key: tuple[float, float]) -> CachedForecast | None: ...

    async def save(self, key: tuple[float, float], cached: CachedForecast) -> None: ...


def forecast_payload(forecast: Forecast) -> dict:
    """The forecast as plain JSON values (for the weather_cache table)."""
    return asdict(forecast)


def forecast_from_payload(payload: object) -> Forecast | None:
    """The forecast saved by forecast_payload(), or None when the payload is not one."""
    try:
        current = payload.get("current")  # type: ignore[union-attr]
        days = [DailyForecast(**day) for day in payload["daily"]]  # type: ignore[index]
        if not days:
            return None
        return Forecast(
            timezone=str(payload.get("timezone") or ""),  # type: ignore[union-attr]
            units=dict(payload["units"]),  # type: ignore[index]
            current=CurrentWeather(**current) if current else None,
            daily=days,
        )
    except (AttributeError, KeyError, TypeError, ValueError):
        return None


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _code(value: object) -> int | None:
    number = _number(value)
    return int(number) if number is not None and number == int(number) else None


def _unit(units: object, field: str, default: str) -> str:
    value = units.get(field) if isinstance(units, dict) else None
    return value if isinstance(value, str) and value else default


def _work_hours_rain(data: dict) -> dict[str, list[float]]:
    """Per Manila date, the hourly precipitation of the working hours 07:00-17:00 found in the
    response. Hourly times are in the response's time zone (timezone=auto); utc_offset_seconds
    converts them to Manila time. Without hourly data, or without a known offset, nothing."""
    hourly = data.get("hourly")
    if not isinstance(hourly, dict):
        return {}
    times, amounts = hourly.get("time"), hourly.get("precipitation")
    if not isinstance(times, list) or not isinstance(amounts, list) or len(times) != len(amounts):
        return {}
    offset = _number(data.get("utc_offset_seconds"))
    if offset is None:
        if data.get("timezone") != "Asia/Manila":
            return {}
        offset = MANILA_UTC_OFFSET_SECONDS
    shift = timedelta(seconds=MANILA_UTC_OFFSET_SECONDS - offset)
    found: dict[str, list[float]] = {}
    for stamp, amount in zip(times, amounts):
        mm = _number(amount)
        if not isinstance(stamp, str) or mm is None:
            continue
        try:
            end = datetime.fromisoformat(stamp) + shift  # the end of the hour, in Manila time
        except ValueError:
            continue
        start = end - timedelta(hours=1)
        if start.hour in WORK_HOUR_STARTS and start.minute == 0:
            found.setdefault(start.date().isoformat(), []).append(mm)
    return found


def parse_forecast(data: object) -> Forecast:
    """The forecast from an Open-Meteo response, or WeatherUnavailableError if it is invalid."""
    if not isinstance(data, dict) or not isinstance(data.get("daily"), dict):
        raise WeatherUnavailableError("The weather response has no daily forecast.")
    daily = data["daily"]
    dates = daily.get("time")
    if not isinstance(dates, list) or not dates:
        raise WeatherUnavailableError("The weather response has no forecast dates.")

    def column(field: str) -> list:
        values = daily.get(field)
        return values if isinstance(values, list) and len(values) == len(dates) else [None] * len(dates)

    codes, highs, lows = column("weather_code"), column("temperature_2m_max"), column("temperature_2m_min")
    rain, chance, wind = column("precipitation_sum"), column("precipitation_probability_max"), column("wind_speed_10m_max")
    gusts, feels_like = column("wind_gusts_10m_max"), column("apparent_temperature_max")
    work_rain = _work_hours_rain(data)
    days: list[DailyForecast] = []
    for index, day in enumerate(dates):
        high, low = _number(highs[index]), _number(lows[index])
        if not isinstance(day, str) or high is None or low is None:
            continue  # a day without temperatures is left out rather than guessed
        hours = work_rain.get(day, [])
        days.append(
            DailyForecast(
                date=day,
                weather_code=_code(codes[index]),
                temperature_max=high,
                temperature_min=low,
                precipitation_sum=_number(rain[index]),
                precipitation_probability_max=_number(chance[index]),
                wind_speed_max=_number(wind[index]),
                wind_gusts_max=_number(gusts[index]),
                apparent_temperature_max=_number(feels_like[index]),
                work_hours_max_precipitation=max(hours) if hours else None,
                work_hours_complete=len(hours) == len(WORK_HOUR_STARTS),
            )
        )
    if not days:
        raise WeatherUnavailableError("The weather response has no usable forecast days.")

    current = None
    raw_current = data.get("current")
    if isinstance(raw_current, dict) and isinstance(raw_current.get("time"), str):
        temperature = _number(raw_current.get("temperature_2m"))
        if temperature is not None:
            current = CurrentWeather(
                time=raw_current["time"],
                temperature=temperature,
                weather_code=_code(raw_current.get("weather_code")),
                relative_humidity=_number(raw_current.get("relative_humidity_2m")),
                precipitation=_number(raw_current.get("precipitation")),
                wind_speed=_number(raw_current.get("wind_speed_10m")),
            )

    daily_units = data.get("daily_units")
    timezone = data.get("timezone")
    return Forecast(
        timezone=timezone if isinstance(timezone, str) else "",
        units={
            "temperature": _unit(daily_units, "temperature_2m_max", "°C"),
            "precipitation": _unit(daily_units, "precipitation_sum", "mm"),
            "precipitation_probability": _unit(daily_units, "precipitation_probability_max", "%"),
            "wind_speed": _unit(daily_units, "wind_speed_10m_max", "km/h"),
        },
        current=current,
        daily=days,
    )


# --- MET Norway (the fallback) ------------------------------------------------------------
# Locationforecast 2.0 gives a timeseries in UTC: hourly steps for about the first 2-3 days, then
# 6-hourly steps. Each step has instant values (temperature, wind in m/s, gusts, humidity) and
# the next 1 or 6 hours (symbol, precipitation in mm, min/max temperature, chance of rain).
# Days are Manila days (Asia/Manila). Only values the answer gives are used: no "feels like"
# temperature (the Alerts then use the actual high, as for any forecast without one), and a
# value missing from every step of a day stays None.

# MET Norway's symbol (without _day/_night/_polartwilight) as the WMO code Open-Meteo uses, so
# the notes, Alerts and icons work the same. Any symbol with "thunder" is a thunderstorm (95).
_MET_SYMBOL_CODES = {
    "clearsky": 0, "fair": 1, "partlycloudy": 2, "cloudy": 3, "fog": 45,
    "lightrain": 61, "rain": 63, "heavyrain": 65,
    "lightrainshowers": 80, "rainshowers": 81, "heavyrainshowers": 82,
    "lightsleet": 66, "sleet": 67, "heavysleet": 67,
    "lightsleetshowers": 66, "sleetshowers": 67, "heavysleetshowers": 67,
    "lightsnow": 71, "snow": 73, "heavysnow": 75,
    "lightsnowshowers": 85, "snowshowers": 85, "heavysnowshowers": 86,
}
_MS_TO_KMH = 3.6


def met_weather_code(symbol: object) -> int | None:
    """The WMO weather code for a MET Norway symbol code, None when it is not known."""
    if not isinstance(symbol, str) or not symbol:
        return None
    name = symbol.split("_", 1)[0]
    if "thunder" in name:
        return 95
    return _MET_SYMBOL_CODES.get(name)


def _met_block(step: dict, name: str) -> tuple[int | None, dict]:
    """(weather code, details) of a step's next_1_hours / next_6_hours, or (None, {})."""
    block = step.get(name)
    if not isinstance(block, dict):
        return None, {}
    summary = block.get("summary")
    details = block.get("details")
    code = met_weather_code(summary.get("symbol_code")) if isinstance(summary, dict) else None
    return code, details if isinstance(details, dict) else {}


def _kmh(value: object) -> float | None:
    number = _number(value)
    return round(number * _MS_TO_KMH, 1) if number is not None else None


@dataclass
class _MetDay:
    temperatures: list[float]
    winds: list[float]
    gusts: list[float]
    chances: list[float]
    codes: list[int]
    rain: float | None = None
    work_hours: dict[int, float] | None = None

    def add_rain(self, mm: float) -> None:
        self.rain = (self.rain or 0.0) + mm


def parse_met_norway(data: object) -> Forecast:
    """The forecast from a MET Norway Locationforecast answer, or WeatherUnavailableError if it
    is invalid. Rain of a 6-hour step counts on the Manila day the step starts."""
    properties = data.get("properties") if isinstance(data, dict) else None
    series = properties.get("timeseries") if isinstance(properties, dict) else None
    if not isinstance(series, list) or not series:
        raise WeatherUnavailableError("The MET Norway response has no timeseries.")
    steps: list[tuple[datetime, dict]] = []
    for item in series:
        if not isinstance(item, dict) or not isinstance(item.get("data"), dict) or not isinstance(item.get("time"), str):
            continue
        try:
            at = datetime.fromisoformat(item["time"].replace("Z", "+00:00"))
        except ValueError:
            continue
        if at.tzinfo is None:
            continue
        steps.append((at.astimezone(timezone.utc), item["data"]))
    steps.sort(key=lambda pair: pair[0])
    if not steps:
        raise WeatherUnavailableError("The MET Norway response has no usable steps.")

    days: dict[str, _MetDay] = {}
    covered_until: datetime | None = None  # rain is counted once for every hour
    for index, (at, step) in enumerate(steps):
        local = at.astimezone(MANILA)
        day = days.setdefault(local.date().isoformat(), _MetDay([], [], [], [], [], None, {}))
        instant = step.get("instant")
        details = instant.get("details") if isinstance(instant, dict) else None
        details = details if isinstance(details, dict) else {}
        for value, into in (
            (_number(details.get("air_temperature")), day.temperatures),
            (_kmh(details.get("wind_speed")), day.winds),
            (_kmh(details.get("wind_speed_of_gust")), day.gusts),
        ):
            if value is not None:
                into.append(value)
        one_code, one = _met_block(step, "next_1_hours")
        six_code, six = _met_block(step, "next_6_hours")
        for code in (one_code, six_code):
            if code is not None:
                day.codes.append(code)
        for block in (one, six):
            chance = _number(block.get("probability_of_precipitation"))
            if chance is not None:
                day.chances.append(chance)
        for field in ("air_temperature_max", "air_temperature_min"):
            value = _number(six.get(field))
            if value is not None:
                day.temperatures.append(value)

        if covered_until is not None and at < covered_until:
            continue
        gap = steps[index + 1][0] - at if index + 1 < len(steps) else None
        one_mm, six_mm = _number(one.get("precipitation_amount")), _number(six.get("precipitation_amount"))
        if one_mm is not None and (gap is None or gap <= timedelta(hours=1) or six_mm is None):
            day.add_rain(one_mm)
            covered_until = at + timedelta(hours=1)
            if local.hour in WORK_HOUR_STARTS and local.minute == 0 and day.work_hours is not None:
                day.work_hours[local.hour] = one_mm
        elif six_mm is not None:
            day.add_rain(six_mm)
            covered_until = at + timedelta(hours=6)

    daily: list[DailyForecast] = []
    for date_text in sorted(days)[:FORECAST_DAYS]:
        day = days[date_text]
        if not day.temperatures:
            continue  # a day without temperatures is left out rather than guessed
        hours = list((day.work_hours or {}).values())
        daily.append(
            DailyForecast(
                date=date_text,
                weather_code=max(day.codes) if day.codes else None,
                temperature_max=max(day.temperatures),
                temperature_min=min(day.temperatures),
                precipitation_sum=round(day.rain, 1) if day.rain is not None else None,
                precipitation_probability_max=max(day.chances) if day.chances else None,
                wind_speed_max=max(day.winds) if day.winds else None,
                wind_gusts_max=max(day.gusts) if day.gusts else None,
                apparent_temperature_max=None,
                work_hours_max_precipitation=max(hours) if hours else None,
                work_hours_complete=len(hours) == len(WORK_HOUR_STARTS),
            )
        )
    if not daily:
        raise WeatherUnavailableError("The MET Norway response has no usable forecast days.")

    current = None
    first_at, first = steps[0]
    instant = first.get("instant")
    details = instant.get("details") if isinstance(instant, dict) else None
    if isinstance(details, dict) and _number(details.get("air_temperature")) is not None:
        one_code, one = _met_block(first, "next_1_hours")
        six_code, _ = _met_block(first, "next_6_hours")
        current = CurrentWeather(
            time=first_at.astimezone(MANILA).strftime("%Y-%m-%dT%H:%M"),
            temperature=_number(details.get("air_temperature")),  # type: ignore[arg-type]
            weather_code=one_code if one_code is not None else six_code,
            relative_humidity=_number(details.get("relative_humidity")),
            precipitation=_number(one.get("precipitation_amount")),
            wind_speed=_kmh(details.get("wind_speed")),
        )
    return Forecast(
        timezone="Asia/Manila",
        units={"temperature": "°C", "precipitation": "mm", "precipitation_probability": "%", "wind_speed": "km/h"},
        current=current,
        daily=daily,
    )


class OpenMeteoClient:
    """Fetches and caches forecasts (Open-Meteo, MET Norway when it fails). One instance is
    shared by the whole backend, so the project page and the Alerts share its cache."""

    def __init__(
        self,
        *,
        base_url: str = OPEN_METEO_URL,
        met_url: str = MET_NORWAY_URL,
        met_user_agent: str = MET_NORWAY_USER_AGENT,
        timeout_seconds: float = TIMEOUT_SECONDS,
        cache_seconds: float = 3600.0,
        transport: httpx.AsyncBaseTransport | None = None,
        clock=time.monotonic,
        wall_clock=lambda: datetime.now(timezone.utc),
        max_concurrent_fetches: int = MAX_CONCURRENT_FETCHES,
        retry_delay_seconds: float = RETRY_DELAY_SECONDS,
        sleep=asyncio.sleep,
        store: WeatherStore | None = None,
        cooldown_seconds: float = OPEN_METEO_COOLDOWN_SECONDS,
        stale_max_seconds: float = STALE_MAX_SECONDS,
        force_met_norway: bool = False,  # WEATHER_FORCE_MET_NORWAY: for testing the fallback only
    ) -> None:
        self.force_met_norway = force_met_norway
        self.base_url = base_url
        self.met_url = met_url
        self.met_user_agent = met_user_agent
        self.timeout_seconds = timeout_seconds
        self.retry_delay_seconds = retry_delay_seconds
        self.sleep = sleep
        self.cache_seconds = cache_seconds
        self.transport = transport
        self.clock = clock
        self.wall_clock = wall_clock
        self.store = store
        self.cooldown_seconds = cooldown_seconds
        self.stale_max_seconds = stale_max_seconds
        # location -> (monotonic time fetched, the forecast with its wall-clock time and provider)
        self._cache: dict[tuple[float, float], tuple[float, CachedForecast]] = {}
        self._locks: dict[tuple[float, float], asyncio.Lock] = {}
        self._fetch_slots = asyncio.Semaphore(max_concurrent_fetches)
        self._open_meteo_paused_until: float | None = None  # monotonic; set by a 429

    @staticmethod
    def params(latitude: float, longitude: float) -> dict[str, str]:
        return {
            "latitude": f"{latitude:.2f}",
            "longitude": f"{longitude:.2f}",
            "current": ",".join(CURRENT_FIELDS),
            "daily": ",".join(DAILY_FIELDS),
            "hourly": ",".join(HOURLY_FIELDS),
            "forecast_days": str(FORECAST_DAYS),
            "timezone": "auto",
            "wind_speed_unit": "kmh",
        }

    @staticmethod
    def location_key(latitude: float, longitude: float) -> tuple[float, float]:
        """The place: latitude/longitude rounded to 2 decimals (about 1 km)."""
        return (round(latitude, 2), round(longitude, 2))

    def _age(self, cached: CachedForecast) -> float:
        fetched_at = cached.fetched_at if cached.fetched_at.tzinfo else cached.fetched_at.replace(tzinfo=timezone.utc)
        return (self.wall_clock() - fetched_at).total_seconds()

    def _remember(self, key: tuple[float, float], cached: CachedForecast, age: float = 0.0) -> None:
        if key not in self._cache and len(self._cache) >= _MAX_CACHED_LOCATIONS:
            oldest = min(self._cache, key=lambda item: self._cache[item][0])
            self._cache.pop(oldest)
            if not (self._locks.get(oldest) and self._locks[oldest].locked()):
                self._locks.pop(oldest, None)
        self._cache[key] = (self.clock() - max(age, 0.0), cached)

    def _fresh(self, key: tuple[float, float], max_age: float) -> CachedForecast | None:
        cached = self._cache.get(key)
        if cached is not None and self.clock() - cached[0] < max_age:
            logger.debug("Weather cache hit (memory) for %.2f,%.2f", *key)
            return cached[1]
        return None

    async def _stored(self, key: tuple[float, float]) -> CachedForecast | None:
        return await self.store.load(key) if self.store is not None else None

    async def _load(self, key: tuple[float, float], max_age: float) -> CachedForecast:
        found = self._fresh(key, max_age)
        if found is not None:
            return found
        # One request at a time per location, so a burst of page loads for one place makes one call.
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            found = self._fresh(key, max_age)
            if found is not None:
                return found
            stored = await self._stored(key)
            if stored is not None and 0 <= self._age(stored) < max_age:
                logger.debug("Weather cache hit (database) for %.2f,%.2f", *key)
                self._remember(key, stored, self._age(stored))
                return stored
            async with self._fetch_slots:
                forecast, provider = await self._fetch_any(*key)
            cached = CachedForecast(forecast, self.wall_clock(), provider=provider)
            self._remember(key, cached)
            if self.store is not None:
                await self.store.save(key, cached)
            return cached

    async def fetch(self, latitude: float, longitude: float, *, max_age: float | None = None) -> CachedForecast:
        """A forecast at most max_age seconds old (default: cache_seconds) with its fetch time
        and provider; WeatherUnavailableError if none."""
        return await self._load(self.location_key(latitude, longitude), self.cache_seconds if max_age is None else max_age)

    async def forecast(self, latitude: float, longitude: float, *, max_age: float | None = None) -> Forecast:
        """A forecast at most max_age seconds old (default: cache_seconds); WeatherUnavailableError if none."""
        return (await self.fetch(latitude, longitude, max_age=max_age)).forecast

    async def forecast_or_last(self, latitude: float, longitude: float, *, max_age: float) -> CachedForecast:
        """Like fetch(), but when both providers fail the last forecast saved for this place is
        returned (stale=True) if it is at most stale_max_seconds old. WeatherUnavailableError
        only when there is none."""
        key = self.location_key(latitude, longitude)
        try:
            return await self._load(key, max_age)
        except WeatherUnavailableError:
            memory = self._cache.get(key)
            candidates = [memory[1]] if memory is not None else []
            stored = await self._stored(key)
            if stored is not None:
                candidates.append(stored)
            usable = [item for item in candidates if self._age(item) <= self.stale_max_seconds]
            if not usable:
                raise
            last = max(usable, key=lambda item: item.fetched_at if item.fetched_at.tzinfo else item.fetched_at.replace(tzinfo=timezone.utc))
            return CachedForecast(last.forecast, last.fetched_at, stale=True, provider=last.provider)

    def _open_meteo_paused(self) -> bool:
        return self._open_meteo_paused_until is not None and self.clock() < self._open_meteo_paused_until

    async def _fetch_any(self, latitude: float, longitude: float) -> tuple[Forecast, str]:
        """Open-Meteo (unless paused after a 429), then MET Norway."""
        if self.force_met_norway:
            logger.info("WEATHER_FORCE_MET_NORWAY is on: using MET Norway for %.4f,%.4f", latitude, longitude)
        elif self._open_meteo_paused():
            logger.info("Open-Meteo is paused after a 429; using MET Norway for %.4f,%.4f", latitude, longitude)
        else:
            try:
                return await self._fetch(latitude, longitude), OPEN_METEO
            except WeatherUnavailableError as error:
                logger.warning("Open-Meteo forecast for %.4f,%.4f unavailable (%s); trying MET Norway", latitude, longitude, error)
        return await self._fetch_met(latitude, longitude), MET_NORWAY

    async def _fetch(self, latitude: float, longitude: float) -> Forecast:
        attempts = 2  # the first request and one retry
        for attempt in range(1, attempts + 1):
            response: httpx.Response | None = None
            try:
                async with httpx.AsyncClient(timeout=self.timeout_seconds, transport=self.transport) as client:
                    response = await client.get(self.base_url, params=self.params(latitude, longitude))
                response.raise_for_status()
                data = response.json()
            except (httpx.HTTPError, ValueError) as error:
                retry = attempt < attempts and _retryable(error)
                logger.warning(
                    "Open-Meteo request for %.4f,%.4f failed (attempt %d of %d%s): %s",
                    latitude, longitude, attempt, attempts, ", retrying" if retry else "", _failure_cause(error, response),
                )
                if _status(error) == 429:
                    # The daily limit of this IP is used up: not retried, and skipped for a while.
                    self._open_meteo_paused_until = self.clock() + self.cooldown_seconds
                if retry:
                    await self.sleep(self.retry_delay_seconds)
                    continue
                raise WeatherUnavailableError("The weather service could not be reached.") from error
            return parse_forecast(data)
        raise AssertionError("unreachable")  # every attempt returns, continues or raises

    async def _fetch_met(self, latitude: float, longitude: float) -> Forecast:
        response: httpx.Response | None = None
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout_seconds, transport=self.transport, headers={"User-Agent": self.met_user_agent}
            ) as client:
                response = await client.get(self.met_url, params={"lat": f"{latitude:.2f}", "lon": f"{longitude:.2f}"})
            response.raise_for_status()
            data = response.json()
        except (httpx.HTTPError, ValueError) as error:
            logger.warning("MET Norway request for %.4f,%.4f failed: %s", latitude, longitude, _failure_cause(error, response))
            raise WeatherUnavailableError("The weather service could not be reached.") from error
        try:
            return parse_met_norway(data)
        except WeatherUnavailableError as error:
            logger.warning("MET Norway forecast for %.4f,%.4f is not usable: %s", latitude, longitude, error)
            raise


def _status(error: Exception) -> int | None:
    return error.response.status_code if isinstance(error, httpx.HTTPStatusError) else None


def _retryable(error: Exception) -> bool:
    """Timeouts, connection errors and 5xx may pass. A 429 (the day's limit) and other errors
    would fail again."""
    status = _status(error)
    if status is not None:
        return status >= 500
    return isinstance(error, (httpx.TimeoutException, httpx.NetworkError))


def _body_start(response: httpx.Response) -> str:
    try:
        return repr(response.text[:_LOGGED_BODY_CHARS])
    except Exception:  # an undecodable body
        return "<unreadable body>"


def _failure_cause(error: Exception, response: httpx.Response | None) -> str:
    """What went wrong, for the log: HTTP status and the start of the body (e.g. 429 "API request
    limit exceeded"), a body that is not JSON, or the httpx error class and message."""
    if isinstance(error, httpx.HTTPStatusError):
        return f"HTTP {error.response.status_code}, body {_body_start(error.response)}"
    if isinstance(error, ValueError) and response is not None:
        return f"the response is not JSON (HTTP {response.status_code}), body {_body_start(response)}"
    message = str(error)
    return f"{type(error).__name__}: {message}" if message else type(error).__name__
