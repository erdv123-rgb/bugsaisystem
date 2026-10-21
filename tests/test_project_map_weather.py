"""Project map location and 7-day weather: project coordinates only, project access rules.

Open-Meteo and Nominatim are replaced by httpx mock transports, so no test calls the
internet. maria admin, ana manager, juan/rosa site engineers, pedro contractor, nobody pending.
"""

import httpx
import pytest

from rag_backend.api import routes
from rag_backend.main import app
from rag_backend.services.geocoding_service import GeocodingUnavailableError, NominatimClient, parse_places
from rag_backend.services.weather_advisory import weather_advisories
from rag_backend.services.weather_service import (
    DailyForecast,
    OpenMeteoClient,
    WeatherUnavailableError,
    parse_forecast,
)

from test_project_members import create_project, people  # noqa: F401

LAT, LON = 17.6132, 121.727


def open_meteo_body(days: int = 7, **daily_overrides) -> dict:
    daily = {
        "time": [f"2026-10-{10 + i:02d}" for i in range(days)],
        "weather_code": [61, 95, 2, 3, 80, 0, 1][:days],
        "temperature_2m_max": [31.2, 30.0, 33.1, 36.0, 32.0, 31.0, 30.5][:days],
        "temperature_2m_min": [24.1, 23.9, 24.0, 25.2, 24.4, 24.0, 23.8][:days],
        "precipitation_sum": [25.4, 12.0, 0.0, 0.2, 3.1, 0.0, 0.0][:days],
        "precipitation_probability_max": [90, 80, 10, 20, 75, 5, 0][:days],
        "wind_speed_10m_max": [22.0, 45.5, 12.0, 10.0, 15.0, 9.0, 8.0][:days],
    }
    daily.update(daily_overrides)
    return {
        "latitude": 17.625,
        "longitude": 121.75,
        "timezone": "Asia/Manila",
        "current": {"time": "2026-10-10T14:00", "temperature_2m": 30.4, "relative_humidity_2m": 74, "precipitation": 0.4, "weather_code": 61, "wind_speed_10m": 11.2},
        "daily_units": {"temperature_2m_max": "°C", "precipitation_sum": "mm", "precipitation_probability_max": "%", "wind_speed_10m_max": "km/h"},
        "daily": daily,
    }


class Recorder:
    """An httpx mock transport that records requests and answers with a fixed handler."""

    def __init__(self, handler):
        self.requests: list[httpx.Request] = []
        self.handler = handler

    def transport(self) -> httpx.MockTransport:
        def respond(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return self.handler(request)

        return httpx.MockTransport(respond)


@pytest.fixture
def weather(client):
    recorder = Recorder(lambda request: httpx.Response(200, json=open_meteo_body()))
    weather_client = OpenMeteoClient(transport=recorder.transport())
    app.dependency_overrides[routes.get_weather_client] = lambda: weather_client
    return recorder


@pytest.fixture
def geocoder(client):
    results = [
        {"display_name": "Tuguegarao City, Cagayan, Philippines", "lat": "17.6131", "lon": "121.7269"},
        {"display_name": "Tuguegarao, Cagayan Valley, Philippines", "lat": "17.6000", "lon": "121.7100"},
    ]
    recorder = Recorder(lambda request: httpx.Response(200, json=results))
    geocoding = NominatimClient(user_agent="TestApp/1.0 (tests)", transport=recorder.transport(), sleep=_no_sleep)
    app.dependency_overrides[routes.get_geocoding_client] = lambda: geocoding
    return recorder


async def _no_sleep(_seconds: float) -> None:
    return None


async def project_with(client, people, code: str, *, coordinates: bool, member: str | None = None) -> str:  # noqa: F811
    project = await create_project(client, people["headers"]["ana"], code)
    if coordinates:
        response = await client.patch(location_url(project), json={"latitude": LAT, "longitude": LON}, headers=people["headers"]["ana"])
        assert response.status_code == 200, response.text
    if member:
        response = await client.post(
            f"/api/v1/projects/{project}/members", json={"user_id": people["ids"][member]}, headers=people["headers"]["ana"]
        )
        assert response.status_code == 201, response.text
    return project


def weather_url(project: str) -> str:
    return f"/api/v1/projects/{project}/weather"


def location_url(project: str) -> str:
    return f"/api/v1/projects/{project}/location"


def geocode_url(project: str) -> str:
    return f"/api/v1/projects/{project}/geocode"


# --- Weather ------------------------------------------------------------------------------


async def test_weather_uses_the_project_coordinates_and_returns_seven_days(client, people, weather) -> None:  # noqa: F811
    project = await project_with(client, people, "PRJ-W1", coordinates=True, member="juan")
    response = await client.get(weather_url(project), headers=people["headers"]["juan"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "ok"
    assert (body["latitude"], body["longitude"]) == (LAT, LON)
    assert len(body["daily"]) == 7
    assert body["daily"][0] == {
        "date": "2026-10-10", "weather_code": 61, "temperature_max": 31.2, "temperature_min": 24.1,
        "precipitation_sum": 25.4, "precipitation_probability_max": 90, "wind_speed_max": 22.0,
    }
    assert body["current"]["temperature"] == 30.4
    assert body["units"] == {"temperature": "°C", "precipitation": "mm", "precipitation_probability": "%", "wind_speed": "km/h"}
    assert body["timezone"] == "Asia/Manila"
    assert "Open-Meteo" in body["source"]

    (request,) = weather.requests
    assert request.url.host == "api.open-meteo.com"
    params = request.url.params
    assert (params["latitude"], params["longitude"]) == ("17.6132", "121.7270")
    assert params["forecast_days"] == "7"
    assert params["timezone"] == "auto"
    for field in ("temperature_2m_max", "temperature_2m_min", "precipitation_sum", "precipitation_probability_max", "wind_speed_10m_max", "weather_code"):
        assert field in params["daily"]


async def test_no_coordinates_means_no_weather_request(client, people, weather) -> None:  # noqa: F811
    project = await project_with(client, people, "PRJ-W2", coordinates=False)
    response = await client.get(weather_url(project), headers=people["headers"]["ana"])
    assert response.status_code == 200
    assert response.json()["status"] == "no-coordinates"
    assert response.json()["daily"] == []
    assert weather.requests == []


async def test_forecast_is_cached_between_page_loads(client, people, weather) -> None:  # noqa: F811
    project = await project_with(client, people, "PRJ-W3", coordinates=True)
    for _ in range(3):
        assert (await client.get(weather_url(project), headers=people["headers"]["ana"])).status_code == 200
    assert len(weather.requests) == 1


@pytest.mark.parametrize(
    "handler",
    [
        lambda request: httpx.Response(500, text="upstream error"),
        lambda request: httpx.Response(200, text="<html>not json</html>"),
        lambda request: httpx.Response(200, json={"error": True, "reason": "bad request"}),
        lambda request: (_ for _ in ()).throw(httpx.ConnectTimeout("timed out")),
        lambda request: (_ for _ in ()).throw(httpx.ConnectError("no network")),
    ],
    ids=["http-500", "not-json", "no-daily-data", "timeout", "network-error"],
)
async def test_weather_failures_are_reported_not_invented(client, people, weather, handler) -> None:  # noqa: F811
    weather.handler = handler
    project = await project_with(client, people, "PRJ-W4", coordinates=True)
    response = await client.get(weather_url(project), headers=people["headers"]["ana"])
    assert response.status_code == 503
    assert response.json() == {"detail": "The weather forecast could not be loaded right now. Please try again later."}


async def test_failed_forecast_is_not_cached(client, people, weather) -> None:  # noqa: F811
    weather.handler = lambda request: httpx.Response(502)
    project = await project_with(client, people, "PRJ-W5", coordinates=True)
    assert (await client.get(weather_url(project), headers=people["headers"]["ana"])).status_code == 503
    weather.handler = lambda request: httpx.Response(200, json=open_meteo_body())
    assert (await client.get(weather_url(project), headers=people["headers"]["ana"])).status_code == 200


async def test_weather_notes_for_site_engineer_and_manager_only(client, people, weather) -> None:  # noqa: F811
    project = await project_with(client, people, "PRJ-W6", coordinates=True, member="pedro")
    body = (await client.get(weather_url(project), headers=people["headers"]["ana"])).json()
    assert body["advisories"]
    assert body["missing_project_data"]
    # The admin manages accounts only: no project data at all.
    assert (await client.get(weather_url(project), headers=people["headers"]["maria"])).status_code == 403
    contractor = (await client.get(weather_url(project), headers=people["headers"]["pedro"])).json()
    assert contractor["status"] == "ok" and len(contractor["daily"]) == 7
    assert contractor["advisories"] is None
    assert contractor["missing_project_data"] == []


async def test_weather_follows_project_access(client, people, weather) -> None:  # noqa: F811
    project = await project_with(client, people, "PRJ-W7", coordinates=True)
    # Not a member: the same 404 as a project that does not exist.
    for username in ("juan", "pedro"):
        assert (await client.get(weather_url(project), headers=people["headers"][username])).status_code == 404
    assert (await client.get(weather_url(project), headers=people["headers"]["nobody"])).status_code == 403
    assert (await client.get(weather_url(project))).status_code == 401
    assert (await client.get(weather_url("00000000-0000-4000-8000-000000000000"), headers=people["headers"]["ana"])).status_code == 404
    assert weather.requests == []


# --- Setting the location -------------------------------------------------------------------


async def test_the_manager_sets_the_location(client, people) -> None:  # noqa: F811
    # Managers open every project, so no membership is needed.
    project = await project_with(client, people, "PRJ-L1", coordinates=False, member="pedro")
    response = await client.patch(location_url(project), json={"latitude": 17.6131234567, "longitude": 121.7269876543}, headers=people["headers"]["ana"])
    assert response.status_code == 200, response.text
    assert (response.json()["latitude"], response.json()["longitude"]) == (17.613123, 121.726988)
    # The project's contractor sees the saved location (view only).
    detail = (await client.get(f"/api/v1/projects/{project}", headers=people["headers"]["pedro"])).json()
    assert (detail["latitude"], detail["longitude"]) == (17.613123, 121.726988)


async def test_who_may_not_set_the_location(client, people) -> None:  # noqa: F811
    project = await project_with(client, people, "PRJ-L3", coordinates=False, member="juan")
    await client.post(f"/api/v1/projects/{project}/members", json={"user_id": people["ids"]["pedro"]}, headers=people["headers"]["ana"])
    other = await project_with(client, people, "PRJ-L3B", coordinates=False)
    body = {"latitude": LAT, "longitude": LON}
    # Only managers set the location: admins, site engineers and the project's own contractor
    # are refused; pending users have no access.
    for username in ("maria", "juan", "pedro", "nobody"):
        assert (await client.patch(location_url(project), json=body, headers=people["headers"][username])).status_code == 403, username
    # The role check comes first, also on a project the contractor is not a member of.
    assert (await client.patch(location_url(other), json=body, headers=people["headers"]["pedro"])).status_code == 403
    assert (await client.patch(location_url(project), json=body)).status_code == 401
    detail = (await client.get(f"/api/v1/projects/{project}", headers=people["headers"]["ana"])).json()
    assert (detail["latitude"], detail["longitude"]) == (None, None)


async def test_a_new_project_gets_coordinates_from_a_manager_only(client, people) -> None:  # noqa: F811
    details = {"project_code": "PRJ-L6", "name": "Located", "location": "Tuguegarao City", "start_date": "2026-01-01", "end_date": "2026-12-31"}
    # Only managers create projects at all, so only they ever send coordinates with one.
    for username in ("maria", "juan"):
        refused = await client.post("/api/v1/projects", json={**details, "latitude": LAT, "longitude": LON}, headers=people["headers"][username])
        assert refused.status_code == 403, username
    assert (await client.get("/api/v1/projects", headers=people["headers"]["ana"])).json() == []  # nothing was created
    created = await client.post("/api/v1/projects", json={**details, "latitude": LAT, "longitude": LON}, headers=people["headers"]["ana"])
    assert created.status_code == 201, created.text
    assert (created.json()["latitude"], created.json()["longitude"]) == (LAT, LON)
    plain = await client.post("/api/v1/projects", json={**details, "project_code": "PRJ-L7"}, headers=people["headers"]["ana"])
    assert plain.status_code == 201, plain.text


@pytest.mark.parametrize(
    "body",
    [
        {"latitude": 91, "longitude": LON},
        {"latitude": LAT, "longitude": -181},
        {"latitude": "north", "longitude": LON},
        {"latitude": LAT},
        {},
        {"latitude": LAT, "longitude": LON, "location": "elsewhere"},
    ],
    ids=["lat-out-of-range", "lon-out-of-range", "not-a-number", "missing-longitude", "empty", "extra-field"],
)
async def test_invalid_locations_are_rejected(client, people, body) -> None:  # noqa: F811
    project = await project_with(client, people, "PRJ-L4", coordinates=False)
    response = await client.patch(location_url(project), json=body, headers=people["headers"]["ana"])
    assert response.status_code == 422
    detail = (await client.get(f"/api/v1/projects/{project}", headers=people["headers"]["ana"])).json()
    assert (detail["latitude"], detail["longitude"]) == (None, None)


async def test_project_creation_still_works_without_coordinates(client, people) -> None:  # noqa: F811
    project = await create_project(client, people["headers"]["ana"], "PRJ-L5")
    detail = (await client.get(f"/api/v1/projects/{project}", headers=people["headers"]["ana"])).json()
    assert (detail["latitude"], detail["longitude"]) == (None, None)


# --- Address search ------------------------------------------------------------------------------


async def test_address_search_suggests_places_without_saving(client, people, geocoder) -> None:  # noqa: F811
    project = await project_with(client, people, "PRJ-G1", coordinates=False, member="pedro")
    response = await client.get(geocode_url(project), headers=people["headers"]["ana"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["query"] == "Tuguegarao City"  # the project's own location by default
    assert [place["latitude"] for place in body["results"]] == [17.6131, 17.6]
    (request,) = geocoder.requests
    assert request.url.host == "nominatim.openstreetmap.org"
    assert request.url.params["q"] == "Tuguegarao City"
    assert request.headers["User-Agent"] == "TestApp/1.0 (tests)"
    detail = (await client.get(f"/api/v1/projects/{project}", headers=people["headers"]["pedro"])).json()
    assert (detail["latitude"], detail["longitude"]) == (None, None)  # a suggestion is never saved


async def test_address_search_uses_typed_address_and_caches(client, people, geocoder) -> None:  # noqa: F811
    project = await project_with(client, people, "PRJ-G2", coordinates=False)
    for _ in range(2):
        response = await client.get(geocode_url(project), params={"q": "  Carig   Sur, Tuguegarao "}, headers=people["headers"]["ana"])
        assert response.json()["query"] == "Carig Sur, Tuguegarao"
    assert len(geocoder.requests) == 1


async def test_address_search_no_match_and_failure(client, people, geocoder) -> None:  # noqa: F811
    project = await project_with(client, people, "PRJ-G3", coordinates=False)
    geocoder.handler = lambda request: httpx.Response(200, json=[])
    response = await client.get(geocode_url(project), params={"q": "nowhere at all"}, headers=people["headers"]["ana"])
    assert response.status_code == 200 and response.json()["results"] == []
    geocoder.handler = lambda request: (_ for _ in ()).throw(httpx.ConnectError("no network"))
    response = await client.get(geocode_url(project), params={"q": "somewhere else"}, headers=people["headers"]["ana"])
    assert response.status_code == 503
    assert "Place the marker on the map" in response.json()["detail"]
    assert (await client.get(geocode_url(project), params={"q": "ab"}, headers=people["headers"]["ana"])).status_code == 422


async def test_address_search_access(client, people, geocoder) -> None:  # noqa: F811
    project = await project_with(client, people, "PRJ-G4", coordinates=False, member="juan")
    await client.post(f"/api/v1/projects/{project}/members", json={"user_id": people["ids"]["pedro"]}, headers=people["headers"]["ana"])
    # The address search is for setting the location: managers only.
    for username in ("maria", "juan", "pedro", "nobody"):
        assert (await client.get(geocode_url(project), headers=people["headers"][username])).status_code == 403, username
    assert geocoder.requests == []


# --- Services -------------------------------------------------------------------------------------


def test_parse_forecast_skips_days_without_temperatures() -> None:
    body = open_meteo_body(temperature_2m_max=[31.2, None, 33.1, 36.0, 32.0, 31.0, 30.5])
    forecast = parse_forecast(body)
    assert len(forecast.daily) == 6
    assert "2026-10-11" not in [day.date for day in forecast.daily]


def test_parse_forecast_keeps_missing_optional_values_empty() -> None:
    body = open_meteo_body()
    del body["daily"]["precipitation_probability_max"]
    del body["current"]
    forecast = parse_forecast(body)
    assert all(day.precipitation_probability_max is None for day in forecast.daily)
    assert forecast.current is None


@pytest.mark.parametrize("body", [None, [], {"daily": {}}, {"daily": {"time": []}}, open_meteo_body(temperature_2m_max=[None] * 7)])
def test_parse_forecast_rejects_unusable_responses(body) -> None:
    with pytest.raises(WeatherUnavailableError):
        parse_forecast(body)


def test_parse_places_drops_invalid_entries() -> None:
    places = parse_places([
        {"display_name": "Good", "lat": "17.6", "lon": "121.7"},
        {"display_name": "Out of range", "lat": "95", "lon": "121.7"},
        {"display_name": "Not a number", "lat": "x", "lon": "121.7"},
        {"lat": "17.6", "lon": "121.7"},
    ])
    assert [place.display_name for place in places] == ["Good"]
    with pytest.raises(GeocodingUnavailableError):
        parse_places({"error": "bad"})


async def test_nominatim_requests_are_at_least_one_second_apart() -> None:
    now = [100.0]
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)
        now[0] += seconds

    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=[]))
    geocoding = NominatimClient(user_agent="TestApp/1.0", transport=transport, clock=lambda: now[0], sleep=sleep)
    await geocoding.search("first place")
    now[0] += 0.25
    await geocoding.search("second place")
    assert waits == [pytest.approx(0.75)]


def day(**values) -> DailyForecast:
    base = dict(date="2026-10-10", weather_code=1, temperature_max=31.0, temperature_min=24.0, precipitation_sum=0.0, precipitation_probability_max=10.0, wind_speed_max=10.0)
    base.update(values)
    return DailyForecast(**base)


def test_advisories_follow_the_forecast_only() -> None:
    assert weather_advisories([day()]) == []
    assert [note.kind for note in weather_advisories([day(weather_code=95, precipitation_sum=30.0)])] == ["thunderstorm"]
    assert [note.kind for note in weather_advisories([day(precipitation_sum=25.0)])] == ["heavy-rain"]
    assert [note.kind for note in weather_advisories([day(precipitation_probability_max=80.0, precipitation_sum=4.0)])] == ["rain-likely"]
    assert [note.kind for note in weather_advisories([day(wind_speed_max=45.0, temperature_max=36.0)])] == ["strong-wind", "heat"]
    assert [note.kind for note in weather_advisories([day(precipitation_probability_max=None, precipitation_sum=None)])] == []


def test_advisories_are_suggestions_not_orders() -> None:
    notes = weather_advisories([day(weather_code=95), day(precipitation_sum=40.0), day(wind_speed_max=60.0), day(temperature_max=38.0)])
    for note in notes:
        assert note.detail.startswith("Consider"), note.detail
        assert "postpone" not in note.detail.lower() and "cancel" not in note.detail.lower()
