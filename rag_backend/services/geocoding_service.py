"""Find a project's address on the map (OpenStreetMap Nominatim, no API key).

Nominatim's usage policy: at most 1 request per second, an identifying User-Agent, results
cached on our side, no autocomplete, and "© OpenStreetMap contributors" attribution. So a
search runs only when the user presses Search, requests are spaced at least one second apart,
and results are cached. A result is only a suggestion: nothing is saved until an authorized
user confirms the location.
"""

import asyncio
import math
import time
from dataclasses import dataclass

import httpx

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
MAX_RESULTS = 5
_MAX_CACHED_QUERIES = 512


class GeocodingUnavailableError(RuntimeError):
    """The address search could not be completed (network error, timeout or invalid response)."""


@dataclass(frozen=True)
class Place:
    display_name: str
    latitude: float
    longitude: float


def parse_places(data: object) -> list[Place]:
    if not isinstance(data, list):
        raise GeocodingUnavailableError("The address search returned an invalid response.")
    places: list[Place] = []
    for item in data:
        if not isinstance(item, dict) or not isinstance(item.get("display_name"), str):
            continue
        try:
            latitude, longitude = float(item.get("lat")), float(item.get("lon"))
        except (TypeError, ValueError):
            continue
        if math.isfinite(latitude) and math.isfinite(longitude) and abs(latitude) <= 90 and abs(longitude) <= 180:
            places.append(Place(item["display_name"], latitude, longitude))
    return places[:MAX_RESULTS]


class NominatimClient:
    """One instance is shared by the whole backend, so the 1-request-per-second limit holds."""

    def __init__(
        self,
        *,
        user_agent: str,
        base_url: str = NOMINATIM_URL,
        timeout_seconds: float = 8.0,
        cache_seconds: float = 24 * 3600.0,
        min_interval_seconds: float = 1.0,
        transport: httpx.AsyncBaseTransport | None = None,
        clock=time.monotonic,
        sleep=asyncio.sleep,
    ) -> None:
        self.user_agent = user_agent
        self.base_url = base_url
        self.timeout_seconds = timeout_seconds
        self.cache_seconds = cache_seconds
        self.min_interval_seconds = min_interval_seconds
        self.transport = transport
        self.clock = clock
        self.sleep = sleep
        self._cache: dict[str, tuple[float, list[Place]]] = {}
        self._lock = asyncio.Lock()
        self._last_request: float | None = None

    async def search(self, query: str) -> list[Place]:
        key = " ".join(query.lower().split())
        cached = self._cache.get(key)
        if cached is not None and cached[0] > self.clock():
            return cached[1]
        async with self._lock:
            cached = self._cache.get(key)
            if cached is not None and cached[0] > self.clock():
                return cached[1]
            if self._last_request is not None:
                wait = self._last_request + self.min_interval_seconds - self.clock()
                if wait > 0:
                    await self.sleep(wait)
            self._last_request = self.clock()
            places = await self._fetch(query)
            if len(self._cache) >= _MAX_CACHED_QUERIES:
                self._cache.pop(min(self._cache, key=lambda item: self._cache[item][0]))
            self._cache[key] = (self.clock() + self.cache_seconds, places)
            return places

    async def _fetch(self, query: str) -> list[Place]:
        params = {"q": query, "format": "jsonv2", "limit": str(MAX_RESULTS)}
        headers = {"User-Agent": self.user_agent, "Accept-Language": "en"}
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds, transport=self.transport) as client:
                response = await client.get(self.base_url, params=params, headers=headers)
            response.raise_for_status()
            data = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise GeocodingUnavailableError("The address search could not be reached.") from error
        return parse_places(data)
