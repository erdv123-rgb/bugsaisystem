"""7-day weather forecast for a PROJECT's stored coordinates (Open-Meteo).

Open-Meteo needs no API key for non-commercial use (limits: 600 calls a minute, 10,000 a
day). Its data is licensed CC BY 4.0, so the page credits "Weather data by Open-Meteo.com".
Forecasts are cached per location for a few minutes, so reloading a project page does not
call the API again. Nothing is invented: an invalid or failed response is reported as
unavailable.
"""

import asyncio
import math
import time
from dataclasses import dataclass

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
)
_MAX_CACHED_LOCATIONS = 256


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


@dataclass(frozen=True)
class Forecast:
    timezone: str
    units: dict[str, str]
    current: CurrentWeather | None
    daily: list[DailyForecast]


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
    days: list[DailyForecast] = []
    for index, day in enumerate(dates):
        high, low = _number(highs[index]), _number(lows[index])
        if not isinstance(day, str) or high is None or low is None:
            continue  # a day without temperatures is left out rather than guessed
        days.append(
            DailyForecast(
                date=day,
                weather_code=_code(codes[index]),
                temperature_max=high,
                temperature_min=low,
                precipitation_sum=_number(rain[index]),
                precipitation_probability_max=_number(chance[index]),
                wind_speed_max=_number(wind[index]),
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
    ) -> None:
        self.base_url = base_url
        self.timeout_seconds = timeout_seconds
        self.cache_seconds = cache_seconds
        self.transport = transport
        self.clock = clock
        self._cache: dict[tuple[float, float], tuple[float, Forecast]] = {}
        self._lock = asyncio.Lock()

    @staticmethod
    def params(latitude: float, longitude: float) -> dict[str, str]:
        return {
            "latitude": f"{latitude:.4f}",
            "longitude": f"{longitude:.4f}",
            "current": ",".join(CURRENT_FIELDS),
            "daily": ",".join(DAILY_FIELDS),
            "forecast_days": str(FORECAST_DAYS),
            "timezone": "auto",
            "wind_speed_unit": "kmh",
        }

    async def forecast(self, latitude: float, longitude: float) -> Forecast:
        key = (round(latitude, 4), round(longitude, 4))
        cached = self._cache.get(key)
        if cached is not None and cached[0] > self.clock():
            return cached[1]
        # One request at a time, so a burst of page loads for the same project makes one call.
        async with self._lock:
            cached = self._cache.get(key)
            if cached is not None and cached[0] > self.clock():
                return cached[1]
            forecast = await self._fetch(*key)
            if len(self._cache) >= _MAX_CACHED_LOCATIONS:
                self._cache.pop(min(self._cache, key=lambda item: self._cache[item][0]))
            self._cache[key] = (self.clock() + self.cache_seconds, forecast)
            return forecast

    async def _fetch(self, latitude: float, longitude: float) -> Forecast:
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds, transport=self.transport) as client:
                response = await client.get(self.base_url, params=self.params(latitude, longitude))
            response.raise_for_status()
            data = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise WeatherUnavailableError("The weather service could not be reached.") from error
        return parse_forecast(data)
