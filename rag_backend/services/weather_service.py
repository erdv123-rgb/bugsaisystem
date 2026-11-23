"""7-day weather forecast for a PROJECT's stored coordinates (Open-Meteo).

Open-Meteo needs no API key for non-commercial use (limits: 600 calls a minute, 10,000 a
day). Its data is licensed CC BY 4.0, so the page credits "Weather data by Open-Meteo.com".
Forecasts are cached per location, so reloading a page does not call the API again: the
project page accepts a forecast up to WEATHER_CACHE_MINUTES old, the dashboard Alerts up to
WEATHER_ALERT_CACHE_MINUTES. Each location has its own lock (a burst of loads for one place
makes one call) and at most MAX_CONCURRENT_FETCHES calls run at once. Nothing is invented: an
invalid or failed response is reported as unavailable; the Alerts may fall back to the last
forecast fetched, shown with the time it was fetched.
"""

import asyncio
import math
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import httpx

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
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
_MAX_CACHED_LOCATIONS = 256
MAX_CONCURRENT_FETCHES = 4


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
    """A forecast with the time it was fetched; stale when the latest fetch failed and an older
    forecast is used instead."""

    forecast: Forecast
    fetched_at: datetime
    stale: bool = False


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


class OpenMeteoClient:
    """Fetches and caches forecasts. One instance is shared by the whole backend."""

    def __init__(
        self,
        *,
        base_url: str = OPEN_METEO_URL,
        timeout_seconds: float = 8.0,
        cache_seconds: float = 600.0,
        transport: httpx.AsyncBaseTransport | None = None,
        clock=time.monotonic,
        wall_clock=lambda: datetime.now(timezone.utc),
        max_concurrent_fetches: int = MAX_CONCURRENT_FETCHES,
    ) -> None:
        self.base_url = base_url
        self.timeout_seconds = timeout_seconds
        self.cache_seconds = cache_seconds
        self.transport = transport
        self.clock = clock
        self.wall_clock = wall_clock
        # location -> (monotonic time fetched, wall-clock time fetched, forecast)
        self._cache: dict[tuple[float, float], tuple[float, datetime, Forecast]] = {}
        self._locks: dict[tuple[float, float], asyncio.Lock] = {}
        self._fetch_slots = asyncio.Semaphore(max_concurrent_fetches)

    @staticmethod
    def params(latitude: float, longitude: float) -> dict[str, str]:
        return {
            "latitude": f"{latitude:.4f}",
            "longitude": f"{longitude:.4f}",
            "current": ",".join(CURRENT_FIELDS),
            "daily": ",".join(DAILY_FIELDS),
            "hourly": ",".join(HOURLY_FIELDS),
            "forecast_days": str(FORECAST_DAYS),
            "timezone": "auto",
            "wind_speed_unit": "kmh",
        }

    @staticmethod
    def location_key(latitude: float, longitude: float) -> tuple[float, float]:
        return (round(latitude, 4), round(longitude, 4))

    def _fresh(self, key: tuple[float, float], max_age: float) -> CachedForecast | None:
        cached = self._cache.get(key)
        if cached is not None and self.clock() - cached[0] < max_age:
            return CachedForecast(cached[2], cached[1])
        return None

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
            async with self._fetch_slots:
                forecast = await self._fetch(*key)
            if key not in self._cache and len(self._cache) >= _MAX_CACHED_LOCATIONS:
                oldest = min(self._cache, key=lambda item: self._cache[item][0])
                self._cache.pop(oldest)
                if not (self._locks.get(oldest) and self._locks[oldest].locked()):
                    self._locks.pop(oldest, None)
            fetched_at = self.wall_clock()
            self._cache[key] = (self.clock(), fetched_at, forecast)
            return CachedForecast(forecast, fetched_at)

    async def forecast(self, latitude: float, longitude: float, *, max_age: float | None = None) -> Forecast:
        """A forecast at most max_age seconds old (default: cache_seconds); WeatherUnavailableError if none."""
        found = await self._load(self.location_key(latitude, longitude), self.cache_seconds if max_age is None else max_age)
        return found.forecast

    async def forecast_or_last(self, latitude: float, longitude: float, *, max_age: float) -> CachedForecast:
        """Like forecast(), but when the fetch fails the last forecast fetched for this place is
        returned (stale=True). WeatherUnavailableError only when there is none at all."""
        key = self.location_key(latitude, longitude)
        try:
            return await self._load(key, max_age)
        except WeatherUnavailableError:
            cached = self._cache.get(key)
            if cached is None:
                raise
            return CachedForecast(cached[2], cached[1], stale=True)

    async def _fetch(self, latitude: float, longitude: float) -> Forecast:
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds, transport=self.transport) as client:
                response = await client.get(self.base_url, params=self.params(latitude, longitude))
            response.raise_for_status()
            data = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise WeatherUnavailableError("The weather service could not be reached.") from error
        return parse_forecast(data)
