"""The weather_cache table: the last forecast fetched for each place (see weather_service.py).

Each read and write opens its own short session (the weather client is shared by every
request, so it never uses a request's session). A database failure is logged and treated as
"nothing cached": the forecast is then fetched as without the table, never failed because of it.
"""

import logging
from datetime import timezone

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from rag_backend.database.models import WeatherCache
from rag_backend.services.weather_service import PROVIDERS, CachedForecast, forecast_from_payload, forecast_payload

logger = logging.getLogger(__name__)


def location_text(key: tuple[float, float]) -> str:
    """The table key of a place: "8.96,125.6" for (8.96, 125.6)."""
    return f"{key[0]:g},{key[1]:g}"


class DatabaseWeatherStore:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self.session_factory = session_factory

    async def load(self, key: tuple[float, float]) -> CachedForecast | None:
        try:
            async with self.session_factory() as session:
                row = await session.get(WeatherCache, location_text(key))
                if row is None:
                    return None
                provider, payload, fetched_at = row.provider, row.payload, row.fetched_at
        except Exception as error:  # the table is a cache: never fail the forecast because of it
            logger.warning("Weather cache could not be read for %s: %s", location_text(key), error)
            return None
        forecast = forecast_from_payload(payload)
        if forecast is None or provider not in PROVIDERS:
            logger.warning("Weather cache for %s is not usable; it is fetched again", location_text(key))
            return None
        if fetched_at.tzinfo is None:  # SQLite returns naive times; they are stored in UTC
            fetched_at = fetched_at.replace(tzinfo=timezone.utc)
        return CachedForecast(forecast, fetched_at, provider=provider)

    async def save(self, key: tuple[float, float], cached: CachedForecast) -> None:
        try:
            async with self.session_factory() as session:
                row = await session.get(WeatherCache, location_text(key))
                if row is None:
                    row = WeatherCache(location_key=location_text(key), latitude=key[0], longitude=key[1])
                    session.add(row)
                row.provider = cached.provider
                row.payload = forecast_payload(cached.forecast)
                row.fetched_at = cached.fetched_at.astimezone(timezone.utc)
                await session.commit()
        except Exception as error:
            logger.warning("Weather cache could not be saved for %s: %s", location_text(key), error)
