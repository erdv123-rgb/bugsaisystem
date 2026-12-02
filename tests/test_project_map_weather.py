"""Project map location and 7-day weather: project coordinates only, project access rules.

Open-Meteo and Nominatim are replaced by httpx mock transports, so no test calls the
internet. maria admin, ana manager, juan/rosa site engineers, pedro contractor, nobody pending.
"""

from datetime import date, datetime, timezone

import httpx
import pytest

from rag_backend.api import routes
from rag_backend.main import app
from rag_backend.services.geocoding_service import GeocodingUnavailableError, NominatimClient, parse_places
from rag_backend.services.weather_advisory import (
    ACTIVITIES_LABEL,
    MISSING_PROJECT_DATA,
    ScheduledActivity,
    activities_at_risk,
    missing_project_data,
    raining_now,
    weather_advisories,
    work_setting,
)
from rag_backend.services.weather_cache import DatabaseWeatherStore
from rag_backend.services.weather_service import (
    CurrentWeather,
    DailyForecast,
    OpenMeteoClient,
    WeatherUnavailableError,
    met_weather_code,
    parse_forecast,
    parse_met_norway,
)

from schedule_files import save_schedule
from test_pert_cpm_submission import DETAILS, storage, submit  # noqa: F401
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
    weather_client = OpenMeteoClient(transport=recorder.transport(), sleep=_no_sleep)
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
    assert "Open-Meteo" in body["source"] and body["provider"] == "open-meteo"

    (request,) = weather.requests
    assert request.url.host == "api.open-meteo.com"
    params = request.url.params
    assert (params["latitude"], params["longitude"]) == ("17.61", "121.73")  # the place: 2 decimals
    assert params["forecast_days"] == "7"
    assert params["timezone"] == "auto"
    for field in ("temperature_2m_max", "temperature_2m_min", "precipitation_sum", "precipitation_probability_max", "wind_speed_10m_max", "weather_code"):
        assert field in params["daily"]
    assert params["hourly"] == "precipitation"  # for the PAGASA heavy-rain note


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


def fails_then(first, then):
    """A handler whose first answer is made by `first` and every later one by `then` (factories
    of a response or an exception, which is raised)."""
    calls = [0]

    def handler(request: httpx.Request) -> httpx.Response:
        calls[0] += 1
        answer = (first if calls[0] == 1 else then)()
        if isinstance(answer, Exception):
            raise answer
        return answer

    return handler


def client_with(handler, *, waits: list[float] | None = None, **options) -> tuple[OpenMeteoClient, Recorder]:
    recorder = Recorder(handler)

    async def sleep(seconds: float) -> None:
        if waits is not None:
            waits.append(seconds)

    return OpenMeteoClient(transport=recorder.transport(), sleep=sleep, **options), recorder


@pytest.mark.parametrize(
    ("first", "expected"),
    [
        (lambda: httpx.Response(429, text='{"error":true,"reason":"API request limit exceeded"}'), "HTTP 429, body '{\"error\":true,\"reason\":\"API request limit exceeded\"}'"),
        (lambda: httpx.Response(503, text="x" * 500), "HTTP 503, body '" + "x" * 300 + "'"),
        (lambda: httpx.ReadTimeout("read timed out"), "ReadTimeout: read timed out"),
        (lambda: httpx.ConnectError("[Errno -3] Temporary failure in name resolution"), "ConnectError: [Errno -3] Temporary failure in name resolution"),
        (lambda: httpx.Response(200, text="<html>not json</html>"), "the response is not JSON (HTTP 200), body '<html>not json</html>'"),
    ],
    ids=["429-limit", "503-body-cut-at-300", "timeout", "connect-error", "not-json"],
)
async def test_the_cause_of_a_failed_request_is_logged(first, expected, caplog) -> None:
    weather_client, _ = client_with(fails_then(first, first))
    with caplog.at_level("WARNING", logger="rag_backend.services.weather_service"), pytest.raises(WeatherUnavailableError):
        await weather_client.forecast(LAT, LON)
    messages = [record.getMessage() for record in caplog.records if record.name == "rag_backend.services.weather_service"]
    assert messages, "nothing was logged"
    assert all(record.levelname == "WARNING" for record in caplog.records if record.name == "rag_backend.services.weather_service")
    open_meteo = [message for message in messages if message.startswith("Open-Meteo request")]
    assert open_meteo[-1].endswith(expected), open_meteo[-1]
    assert "17.6100,121.7300" in open_meteo[-1]
    # MET Norway was tried after it, and its failure is logged the same way.
    assert any(message.startswith("MET Norway request for 17.6100,121.7300 failed: ") for message in messages)


@pytest.mark.parametrize(
    "first",
    [
        lambda: httpx.Response(500), lambda: httpx.Response(502),
        lambda: httpx.ConnectTimeout("timed out"), lambda: httpx.ReadTimeout("timed out"), lambda: httpx.ConnectError("no network"),
    ],
    ids=["500", "502", "connect-timeout", "read-timeout", "connect-error"],
)
async def test_a_passing_failure_is_retried_once_after_a_second(first, caplog) -> None:
    waits: list[float] = []
    weather_client, recorder = client_with(fails_then(first, lambda: httpx.Response(200, json=open_meteo_body())), waits=waits)
    with caplog.at_level("WARNING", logger="rag_backend.services.weather_service"):
        forecast = await weather_client.forecast(LAT, LON)
    assert len(forecast.daily) == 7
    assert len(recorder.requests) == 2 and waits == [1.0]
    (message,) = [record.getMessage() for record in caplog.records if record.name == "rag_backend.services.weather_service"]
    assert "attempt 1 of 2, retrying" in message


@pytest.mark.parametrize(
    "answer",
    [
        lambda: httpx.Response(429, text="Daily API request limit exceeded"), lambda: httpx.Response(400, text='{"reason":"Invalid latitude"}'),
        lambda: httpx.Response(404), lambda: httpx.Response(200, text="not json"),
    ],
    ids=["429", "400", "404", "not-json"],
)
async def test_other_failures_are_not_retried(answer) -> None:
    waits: list[float] = []
    weather_client, recorder = client_with(fails_then(answer, answer), waits=waits)
    with pytest.raises(WeatherUnavailableError):
        await weather_client.forecast(LAT, LON)
    # One Open-Meteo request, then MET Norway once (it fails the same way here).
    assert hosts(recorder) == ["api.open-meteo.com", "api.met.no"] and waits == []


async def test_a_retry_that_fails_again_goes_to_met_norway(caplog) -> None:
    waits: list[float] = []
    weather_client, recorder = client_with(lambda request: httpx.Response(503, text="busy"), waits=waits)
    with caplog.at_level("WARNING", logger="rag_backend.services.weather_service"), pytest.raises(WeatherUnavailableError):
        await weather_client.forecast(LAT, LON)
    assert hosts(recorder) == ["api.open-meteo.com", "api.open-meteo.com", "api.met.no"] and waits == [1.0]
    messages = [record.getMessage() for record in caplog.records if record.name == "rag_backend.services.weather_service"]
    assert "attempt 1 of 2, retrying" in messages[0] and "attempt 2 of 2)" in messages[1]
    assert messages[-1].startswith("MET Norway request for 17.6100,121.7300 failed: HTTP 503")


def test_the_default_timeout_is_eight_seconds() -> None:
    # Open-Meteo, its retry and MET Norway: 3 x 8 + 1 = 25 s, below the page's 30 s.
    assert OpenMeteoClient().timeout_seconds == 8.0


async def test_a_failed_refresh_shows_the_last_forecast_with_its_time(client, people) -> None:  # noqa: F811
    clock = [1000.0]
    fetched = datetime(2026, 11, 30, 2, 5, tzinfo=timezone.utc)
    weather_client, recorder = client_with(
        lambda request: httpx.Response(200, json=open_meteo_body()), clock=lambda: clock[0], wall_clock=lambda: fetched
    )
    app.dependency_overrides[routes.get_weather_client] = lambda: weather_client
    project = await project_with(client, people, "PRJ-W9", coordinates=True)

    fresh = (await client.get(weather_url(project), headers=people["headers"]["ana"])).json()
    assert (fresh["stale"], fresh["fetched_at"]) == (False, "2026-11-30T02:05:00Z")

    clock[0] += weather_client.cache_seconds + 1  # older than the page's cache: fetched again, and it fails
    recorder.handler = lambda request: httpx.Response(429, text="API request limit exceeded")
    response = await client.get(weather_url(project), headers=people["headers"]["ana"])
    assert response.status_code == 200, response.text
    stale = response.json()
    assert (stale["stale"], stale["fetched_at"], stale["provider"]) == (True, "2026-11-30T02:05:00Z", "open-meteo")
    # The same forecast notes; "Raining now" only from a fresh forecast, since the old one's current weather is past.
    assert any(note["kind"] == "raining-now" for note in fresh["advisories"])
    assert stale["daily"] == fresh["daily"] and stale["advisories"] == [note for note in fresh["advisories"] if note["kind"] != "raining-now"]
    # The first fetch, then the failed refresh: Open-Meteo's 429 (not retried) and MET Norway.
    assert hosts(recorder) == ["api.open-meteo.com", "api.open-meteo.com", "api.met.no"]

    # Another project with no forecast fetched for its place: still 503.
    other = await create_project(client, people["headers"]["ana"], "PRJ-W10")
    moved = await client.patch(location_url(other), json={"latitude": 10.0, "longitude": 120.0}, headers=people["headers"]["ana"])
    assert moved.status_code == 200, moved.text
    assert (await client.get(weather_url(other), headers=people["headers"]["ana"])).status_code == 503


def hosts(recorder: Recorder) -> list[str]:
    return [request.url.host for request in recorder.requests]


# --- MET Norway (the fallback) and the weather_cache table -------------------------------------


def met_step(time: str, temperature: float, *, wind: float = 2.0, gust: float | None = None, one=None, six=None) -> dict:
    """A Locationforecast step: one = (symbol, mm) for the next hour, six = (symbol, mm, max, min)."""
    details = {"air_temperature": temperature, "wind_speed": wind, "relative_humidity": 80.0}
    if gust is not None:
        details["wind_speed_of_gust"] = gust
    data: dict = {"instant": {"details": details}}
    if one is not None:
        data["next_1_hours"] = {"summary": {"symbol_code": one[0]}, "details": {"precipitation_amount": one[1]}}
    if six is not None:
        data["next_6_hours"] = {
            "summary": {"symbol_code": six[0]},
            "details": {"precipitation_amount": six[1], "air_temperature_max": six[2], "air_temperature_min": six[3]},
        }
    return {"time": time, "data": data}


def met_body(hourly: dict[int, tuple[str, float]] | None = None, *, six_hourly: bool = True, gust: float | None = None) -> dict:
    """MET Norway's answer: hourly steps for 10 Oct 2026 (Manila; 00:00 Manila = 16:00 UTC the day
    before), then 6-hourly steps. hourly maps a Manila hour to (symbol, mm in the next hour)."""
    hourly = hourly or {}
    steps = []
    for hour in range(24):
        utc_hour = (hour + 16) % 24
        day = "09" if hour < 8 else "10"
        steps.append(met_step(f"2026-10-{day}T{utc_hour:02d}:00:00Z", 24.0 + hour / 3, wind=10.0 if hour == 14 else 2.0,
                              gust=gust, one=hourly.get(hour, ("cloudy", 0.0))))
    if six_hourly:
        steps += [
            met_step("2026-10-10T18:00:00Z", 25.0, six=("rain", 12.0, 30.0, 24.0)),  # 02:00 on 11 Oct, Manila
            met_step("2026-10-11T00:00:00Z", 27.0, six=("partlycloudy_day", 0.0, 32.0, 25.0)),
            met_step("2026-10-11T06:00:00Z", 30.0, six=("lightrainshowers_day", 1.0, 31.0, 26.0)),
            met_step("2026-10-11T12:00:00Z", 26.0, six=("lightrain", 5.0, 27.0, 24.5)),  # 20:00-02:00: counts on 11 Oct
            met_step("2026-10-11T18:00:00Z", 24.0, six=("fair_night", 0.0, 26.0, 23.0)),
        ]
    return {"type": "Feature", "properties": {"meta": {"units": {"air_temperature": "celsius", "wind_speed": "m/s"}}, "timeseries": steps}}


def by_host(open_meteo, met):
    """A handler answering Open-Meteo and MET Norway requests with their own factories."""

    def handler(request: httpx.Request) -> httpx.Response:
        answer = (open_meteo if request.url.host == "api.open-meteo.com" else met)()
        if isinstance(answer, Exception):
            raise answer
        return answer

    return handler


def test_met_symbols_become_wmo_codes() -> None:
    assert [met_weather_code(symbol) for symbol in ("clearsky_day", "partlycloudy_night", "cloudy", "heavyrain", "rainshowers_day")] == [0, 2, 3, 65, 81]
    assert met_weather_code("rainshowersandthunder_day") == 95 and met_weather_code("heavyrainandthunder") == 95
    assert met_weather_code("something_new") is None and met_weather_code(None) is None


def test_parse_met_norway_makes_manila_days_in_open_meteo_units() -> None:
    forecast = parse_met_norway(met_body({12: ("rainandthunder_day", 2.0), 15: ("heavyrain", 7.6), 18: ("lightrain", 1.0)}, gust=25.0))
    assert forecast.timezone == "Asia/Manila"
    assert forecast.units == {"temperature": "°C", "precipitation": "mm", "precipitation_probability": "%", "wind_speed": "km/h"}
    first, second, *rest = forecast.daily
    assert first.date == "2026-10-10" and second.date == "2026-10-11"
    assert first.weather_code == 95  # the most severe symbol of the day
    assert (first.temperature_min, first.temperature_max) == (24.0, pytest.approx(24.0 + 23 / 3))
    assert first.precipitation_sum == 10.6
    assert first.wind_speed_max == 36.0 and first.wind_gusts_max == 90.0  # m/s to km/h
    assert first.apparent_temperature_max is None  # MET Norway gives no feels-like value
    # The PAGASA hourly rule: the hours starting 07:00-16:00 Manila, each from its own hourly step.
    assert first.work_hours_max_precipitation == 7.6 and first.work_hours_complete is True
    # 6-hourly days: the steps' max/min and rain, a 6-hour step counted on the day it starts.
    assert (second.temperature_max, second.temperature_min, second.precipitation_sum) == (32.0, 24.0, 18.0)
    assert second.work_hours_max_precipitation is None and second.work_hours_complete is False
    assert second.weather_code == 80  # the highest WMO code of the day, as Open-Meteo's daily code
    assert [day.date for day in rest] == ["2026-10-12"]
    assert forecast.current is not None
    assert (forecast.current.time, forecast.current.temperature, forecast.current.weather_code) == ("2026-10-10T00:00", 24.0, 3)


def test_heavy_rain_from_a_met_norway_answer() -> None:
    forecast = parse_met_norway(met_body({15: ("heavyrain", 7.6)}, six_hourly=False))
    assert [note.title for note in weather_advisories(forecast.daily)] == ["Heavy rain (PAGASA: 7.5 mm or more in an hour)"]
    # 7.4 mm at most in an hour, and less than 20 mm in the day: no note.
    assert weather_advisories(parse_met_norway(met_body({15: ("heavyrain", 7.4)}, six_hourly=False)).daily) == []


@pytest.mark.parametrize("body", [None, {}, {"properties": {"timeseries": []}}, {"properties": {"timeseries": [{"time": "x", "data": {}}]}}])
def test_parse_met_norway_rejects_unusable_answers(body) -> None:
    with pytest.raises(WeatherUnavailableError):
        parse_met_norway(body)


async def test_met_norway_is_used_when_open_meteo_fails(client, people) -> None:  # noqa: F811
    recorder = Recorder(by_host(lambda: httpx.Response(503, text="busy"), lambda: httpx.Response(200, json=met_body())))
    weather_client = OpenMeteoClient(transport=recorder.transport(), sleep=_no_sleep)
    app.dependency_overrides[routes.get_weather_client] = lambda: weather_client
    project = await project_with(client, people, "PRJ-W11", coordinates=True)
    response = await client.get(weather_url(project), headers=people["headers"]["ana"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["provider"], body["source"], body["stale"]) == ("met-norway", "MET Norway (CC BY 4.0)", False)
    assert body["timezone"] == "Asia/Manila" and body["daily"][0]["date"] == "2026-10-10"
    met = recorder.requests[-1]
    assert met.url.host == "api.met.no" and met.url.path == "/weatherapi/locationforecast/2.0/complete"
    assert (met.url.params["lat"], met.url.params["lon"]) == ("17.61", "121.73")
    assert met.headers["User-Agent"] == "BugsAI/1.0 https://github.com/erdv123-rgb/bugsaisystem"
    # Reloading uses the cached MET Norway forecast: no new request.
    again = await client.get(weather_url(project), headers=people["headers"]["ana"])
    assert again.json()["provider"] == "met-norway" and len(recorder.requests) == 3


async def test_a_429_pauses_open_meteo_for_an_hour() -> None:
    clock = [1000.0]
    weather_client, recorder = client_with(
        by_host(lambda: httpx.Response(429, text="Daily API request limit exceeded"), lambda: httpx.Response(200, json=met_body())),
        clock=lambda: clock[0],
    )
    assert (await weather_client.fetch(LAT, LON, max_age=60)).provider == "met-norway"
    assert hosts(recorder) == ["api.open-meteo.com", "api.met.no"]  # the 429 was not retried
    clock[0] += 61  # the forecast is older than 60 s; Open-Meteo is still paused
    await weather_client.fetch(LAT, LON, max_age=60)
    assert hosts(recorder)[2:] == ["api.met.no"]
    clock[0] += 3600  # the hour is over: Open-Meteo is tried again
    recorder.handler = by_host(lambda: httpx.Response(200, json=open_meteo_body()), lambda: httpx.Response(500))
    assert (await weather_client.fetch(LAT, LON, max_age=60)).provider == "open-meteo"
    assert hosts(recorder)[3:] == ["api.open-meteo.com"]


async def test_forcing_met_norway_skips_open_meteo() -> None:
    weather_client, recorder = client_with(by_host(lambda: httpx.Response(200, json=open_meteo_body()), lambda: httpx.Response(200, json=met_body())),
                                           force_met_norway=True)
    assert (await weather_client.fetch(LAT, LON)).provider == "met-norway"
    assert hosts(recorder) == ["api.met.no"]
    assert OpenMeteoClient().force_met_norway is False


async def test_the_forecast_is_kept_in_the_database_across_restarts(session_factory) -> None:
    store = DatabaseWeatherStore(session_factory)
    fetched = datetime(2026, 11, 30, 2, 0, tzinfo=timezone.utc)
    now = [fetched]

    def restarted(handler):
        """A new client (as after a restart: empty memory) on the same table."""
        return client_with(handler, wall_clock=lambda: now[0], store=store)

    first, recorder = restarted(by_host(lambda: httpx.Response(429), lambda: httpx.Response(200, json=met_body())))
    saved = await first.forecast_or_last(LAT, LON, max_age=3600)
    assert saved.provider == "met-norway"

    now[0] = datetime(2026, 11, 30, 2, 59, tzinfo=timezone.utc)  # 59 minutes later: fresh, no call
    second, recorder = restarted(lambda request: httpx.Response(500))
    found = await second.forecast_or_last(LAT, LON, max_age=3600)
    assert recorder.requests == [] and (found.provider, found.fetched_at, found.stale) == ("met-norway", fetched, False)
    assert found.forecast == saved.forecast

    now[0] = datetime(2026, 11, 30, 3, 1, tzinfo=timezone.utc)  # 61 minutes: fetched again; both fail
    third, recorder = restarted(lambda request: httpx.Response(500))
    stale = await third.forecast_or_last(LAT, LON, max_age=3600)
    assert (stale.stale, stale.fetched_at, stale.provider) == (True, fetched, "met-norway") and len(recorder.requests) == 3
    with pytest.raises(WeatherUnavailableError):  # without the fallback (the general weather, the memo)
        await third.forecast(LAT, LON, max_age=3600)

    now[0] = datetime(2026, 12, 1, 2, 1, tzinfo=timezone.utc)  # more than 24 hours old: not shown
    fourth, _ = restarted(lambda request: httpx.Response(500))
    with pytest.raises(WeatherUnavailableError):
        await fourth.forecast_or_last(LAT, LON, max_age=3600)

    # A new forecast replaces the row of the place.
    fifth, _ = restarted(by_host(lambda: httpx.Response(200, json=open_meteo_body()), lambda: httpx.Response(500)))
    assert (await fifth.forecast_or_last(LAT, LON, max_age=3600)).provider == "open-meteo"
    reloaded = await store.load(OpenMeteoClient.location_key(LAT, LON))
    assert reloaded is not None and reloaded.provider == "open-meteo" and reloaded.fetched_at == now[0]


async def test_a_broken_table_does_not_break_the_forecast(caplog) -> None:
    def broken():
        raise RuntimeError("database is down")

    weather_client, recorder = client_with(lambda request: httpx.Response(200, json=open_meteo_body()), store=DatabaseWeatherStore(broken))
    with caplog.at_level("WARNING", logger="rag_backend.services.weather_cache"):
        assert (await weather_client.forecast_or_last(LAT, LON, max_age=3600)).provider == "open-meteo"
    assert len(recorder.requests) == 1
    assert any("could not be read" in record.getMessage() for record in caplog.records)
    assert any("could not be saved" in record.getMessage() for record in caplog.records)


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


def hourly_body(amounts_by_hour: dict[str, float | None], *, utc_offset_seconds: int | None = 28800) -> dict:
    """An Open-Meteo answer with hourly precipitation; hours not given are 0 mm (2026-10-10 local)."""
    body = open_meteo_body(days=1)
    times = [f"2026-10-10T{hour:02d}:00" for hour in range(24)]
    body["hourly"] = {"time": times, "precipitation": [amounts_by_hour.get(stamp[-5:], 0.0) for stamp in times]}
    if utc_offset_seconds is None:
        body.pop("utc_offset_seconds", None)
    else:
        body["utc_offset_seconds"] = utc_offset_seconds
    return body


def test_parse_forecast_takes_the_wettest_working_hour() -> None:
    # Open-Meteo's hourly value is the PRECEDING hour: 07:00-08:00 is stamped 08:00, 16:00-17:00 is 17:00.
    (day_,) = parse_forecast(hourly_body({"07:00": 30.0, "08:00": 2.0, "12:00": 5.5, "17:00": 6.0, "18:00": 40.0})).daily
    assert day_.work_hours_max_precipitation == 6.0  # 06:00-07:00 and 17:00-18:00 are outside 07:00-17:00
    assert day_.work_hours_complete is True


def test_parse_forecast_converts_hourly_times_to_manila() -> None:
    # The same hours given in UTC (offset 0): 08:00 Manila is 00:00 UTC, 17:00 Manila is 09:00 UTC.
    (day_,) = parse_forecast(hourly_body({"00:00": 8.0, "10:00": 50.0}, utc_offset_seconds=0)).daily
    assert day_.work_hours_max_precipitation == 8.0 and day_.work_hours_complete is True
    # No offset: Manila time is assumed only when the answer says Asia/Manila.
    assert parse_forecast(hourly_body({"12:00": 9.0}, utc_offset_seconds=None)).daily[0].work_hours_max_precipitation == 9.0
    body = hourly_body({"12:00": 9.0}, utc_offset_seconds=None)
    body["timezone"] = "Asia/Tokyo"
    assert parse_forecast(body).daily[0].work_hours_max_precipitation is None


def test_parse_forecast_without_hourly_data() -> None:
    (first, *_) = parse_forecast(open_meteo_body()).daily
    assert first.work_hours_max_precipitation is None and first.work_hours_complete is False
    # Some working hours missing: the hours found count, but the day is not complete.
    (day_,) = parse_forecast(hourly_body({"09:00": 3.0, "10:00": None, "11:00": None})).daily
    assert day_.work_hours_max_precipitation == 3.0 and day_.work_hours_complete is False


def test_heavy_rain_follows_pagasa_hourly_rule() -> None:
    hourly = dict(work_hours_complete=True, precipitation_probability_max=10.0)
    (note,) = weather_advisories([day(work_hours_max_precipitation=7.5, precipitation_sum=9.0, **hourly)])
    assert note.kind == "heavy-rain" and note.title == "Heavy rain (PAGASA: 7.5 mm or more in an hour)"
    assert note.detail.startswith("Consider") and "7.5 mm" in note.detail
    # Just under 7.5 mm in every working hour: no heavy-rain note, even with a large daily total.
    assert weather_advisories([day(work_hours_max_precipitation=7.4, precipitation_sum=60.0, **hourly)]) == []
    # A thunderstorm still takes the place of the rain note.
    assert [n.kind for n in weather_advisories([day(weather_code=95, work_hours_max_precipitation=12.0, **hourly)])] == ["thunderstorm"]
    # 7.5 mm in an hour flags the day even when other working hours have no value.
    assert [n.kind for n in weather_advisories([day(work_hours_max_precipitation=8.0, work_hours_complete=False)])] == ["heavy-rain"]


def test_heavy_rain_falls_back_to_daily_total_without_hourly_data() -> None:
    (note,) = weather_advisories([day(precipitation_sum=20.0)])  # no hourly values at all
    assert note.kind == "heavy-rain" and note.title == "Heavy rain forecast (20 mm forecast)"
    assert "No hourly forecast" in note.detail
    assert weather_advisories([day(precipitation_sum=19.9)]) == []
    # Hourly values for only some working hours, none of them 7.5 mm: the daily rule still applies.
    assert [n.kind for n in weather_advisories([day(precipitation_sum=25.0, work_hours_max_precipitation=3.0)])] == ["heavy-rain"]


def test_rain_expected_from_daily_total_when_no_chance_is_given() -> None:
    hourly = dict(work_hours_complete=True, work_hours_max_precipitation=3.0, precipitation_probability_max=None)
    (note,) = weather_advisories([day(precipitation_sum=24.5, **hourly)])  # MET Norway: no chance of rain
    assert note.kind == "rain-likely" and note.title == "Rain expected (24.5 mm forecast)"
    assert note.detail.startswith("Consider") and "10 mm" in note.detail
    assert [n.kind for n in weather_advisories([day(precipitation_sum=10.0, **hourly)])] == ["rain-likely"]
    assert weather_advisories([day(precipitation_sum=9.9, **hourly)]) == []
    # With a chance of rain given, only the chance decides "rain likely".
    assert weather_advisories([day(precipitation_sum=15.0, precipitation_probability_max=40.0, work_hours_complete=True, work_hours_max_precipitation=3.0)]) == []
    # Heavy rain still takes its place.
    assert [n.kind for n in weather_advisories([day(precipitation_sum=24.5, **{**hourly, "work_hours_max_precipitation": 8.0})])] == ["heavy-rain"]


def test_raining_now_follows_the_current_weather() -> None:
    def current(code: int | None, mm: float | None) -> CurrentWeather:
        return CurrentWeather(time="2026-12-02T20:00", temperature=24.0, weather_code=code, relative_humidity=99.0, precipitation=mm, wind_speed=13.0)

    note = raining_now(current(65, 1.9))
    assert note is not None and note.kind == "raining-now" and note.date == "2026-12-02"
    assert note.title == "Raining now (1.9 mm)" and note.detail.startswith("Consider")
    assert raining_now(current(3, 0.4)) is not None  # rain measured, whatever the code
    assert raining_now(current(80, None)).title == "Raining now"  # type: ignore[union-attr]
    assert raining_now(current(3, 0.0)) is None
    assert raining_now(current(None, None)) is None
    assert raining_now(None) is None


def test_heavy_rain_from_an_open_meteo_answer() -> None:
    forecast = parse_forecast(hourly_body({"15:00": 7.6}))
    assert [note.title for note in weather_advisories(forecast.daily)] == ["Heavy rain (PAGASA: 7.5 mm or more in an hour)"]


def test_advisories_are_suggestions_not_orders() -> None:
    notes = weather_advisories([day(weather_code=95), day(precipitation_sum=40.0), day(wind_speed_max=60.0), day(temperature_max=38.0)])
    for note in notes:
        assert note.detail.startswith("Consider"), note.detail
        assert "postpone" not in note.detail.lower() and "cancel" not in note.detail.lower()


# --- Activities on risky days (Stage 5) -------------------------------------------------------


def scheduled(code: str, description: str, *, start: str = "2026-10-01", finish: str = "2026-10-31", setting: str | None = None,
              critical: bool = False, complete: bool = False) -> ScheduledActivity:
    return ScheduledActivity(code, description, date.fromisoformat(start), date.fromisoformat(finish), setting, critical, complete)


def test_outdoor_and_critical_activities_are_flagged_on_days_with_notes() -> None:
    notes = weather_advisories([day(date="2026-10-10", precipitation_sum=30.0), day(date="2026-10-11")])
    activities = [
        scheduled("A", "Footing concrete", setting="outdoor"),
        scheduled("B", "Electrical rough-in", setting="indoor"),
        scheduled("C", "Ceiling works", setting="indoor", critical=True),
        scheduled("D", "Wall tiling", setting="mixed"),
        scheduled("E", "Interior painting"),  # no setting and nothing outdoor in the description
    ]
    flagged = activities_at_risk(notes, activities)
    # Only the day with a note; critical first, then the schedule's order. Indoor non-critical work is left out.
    assert [(item.date, item.code) for item in flagged] == [("2026-10-10", "C"), ("2026-10-10", "A"), ("2026-10-10", "D")]
    critical = flagged[0]
    assert critical.is_critical and critical.setting == "indoor" and critical.risks == ("heavy-rain",)
    assert "critical path" in critical.reason and "heavy rain forecast" in critical.reason
    assert flagged[1].reason.startswith("Outdoor work.")


def test_only_activities_planned_that_day_and_not_complete_are_flagged() -> None:
    notes = weather_advisories([day(date="2026-10-10", weather_code=95)])
    activities = [
        scheduled("A", "Excavation", setting="outdoor", finish="2026-10-09"),  # finished before
        scheduled("B", "Excavation", setting="outdoor", start="2026-10-11"),  # starts after
        scheduled("C", "Excavation", setting="outdoor", start="2026-10-10", finish="2026-10-10"),
        scheduled("D", "Excavation", setting="outdoor", complete=True),  # 100% already
    ]
    assert [item.code for item in activities_at_risk(notes, activities)] == ["C"]
    assert activities_at_risk([], activities) == []


# Item names from a real PERT-CPM (Completion of Gent's Dormitory Phase II).
@pytest.mark.parametrize(("description", "expected"), [
    ("Structure Excavation ( Common Soil)", "likely-outdoor"),
    ("Embankment from Borrow (Common Soil)", "likely-outdoor"),
    ("Metal Roofing (Roof Sheets, Bended Materials and Insulation Foam)", "likely-outdoor"),
    ("Catch Basin and Concrete Drainage", "likely-outdoor"),
    ("Aluminum Cladding", "likely-outdoor"),
    ("Main Pumping Station-Pump House", "likely-outdoor"),
    ("Rental of Steel Formworks and Steel Scaffoldings", "not-set"),
    ("Mobilization/ Demobilization", "not-set"),
    ("Permits and Licenses", "not-set"),
    ("Phenolic Board (Toilet Partition)", "not-set"),
    ("STRUCTURE EXCAVATION (COMMON SOIL)", "likely-outdoor"),
    ("Structural Concrete, Class A, 28 days", "likely-outdoor"),
    ("Reinforcing Steel (Deformed), Grade 60", "likely-outdoor"),
    ("Clearing and Grubbing", "likely-outdoor"),
    ("Roofing (Pre-painted Rib Type)", "likely-outdoor"),
    ("Ceiling (Metal Frame, Gypsum Board)", "not-set"),
    ("Glazed Tiles", "not-set"),
    ("Wires and Wiring Devices", "not-set"),
])
def test_outdoor_work_is_recognised_from_the_description_only_without_a_setting(description, expected) -> None:
    assert work_setting(scheduled("X", description)) == expected
    # The file's work setting always wins.
    assert work_setting(scheduled("X", description, setting="indoor")) == "indoor"


def test_likely_outdoor_is_said_to_come_from_the_description() -> None:
    flagged = activities_at_risk(weather_advisories([day(date="2026-10-10", wind_speed_max=50.0)]), [scheduled("A", "Roofing works")])
    assert flagged[0].setting == "likely-outdoor"
    assert flagged[0].reason.startswith("Likely outdoor work (from its description).")
    assert "strong wind forecast" in flagged[0].reason
    for word in ("postpone", "cancel", "stop", "must"):
        assert word not in flagged[0].reason.lower()


def test_activities_are_dropped_from_what_the_notes_do_not_consider_once_a_schedule_exists() -> None:
    assert missing_project_data(False) == list(MISSING_PROJECT_DATA)
    assert ACTIVITIES_LABEL in missing_project_data(False)
    assert ACTIVITIES_LABEL not in missing_project_data(True)
    assert len(missing_project_data(True)) == len(MISSING_PROJECT_DATA) - 1


async def test_weather_notes_list_the_projects_activities_on_risky_days(client, people, weather, storage) -> None:  # noqa: F811
    response = await submit(client, people["headers"]["ana"], details={**DETAILS, "project_code": "PRJ-W8"})
    assert response.status_code == 201, response.text
    project = response.json()["id"]
    before = (await client.get(weather_url(project), headers=people["headers"]["ana"])).json()
    assert before["has_schedule"] is False and before["activities_at_risk"] == []
    assert ACTIVITIES_LABEL in before["missing_project_data"]

    # No dependencies: every activity starts on the project start date (5 Jan 2026); the forecast is 10-16 Oct.
    saved = await save_schedule(client, people["headers"]["ana"], project, [
        {"code": "A", "description": "Structure excavation", "duration_days": 300, "work_setting": "outdoor"},
        {"code": "B", "description": "Roofing works", "duration_days": 300},
        {"code": "C", "description": "Electrical rough-in", "duration_days": 300, "work_setting": "indoor"},
        {"code": "D", "description": "Clearing and grubbing", "duration_days": 200, "work_setting": "outdoor"},  # ends in July
    ])
    assert saved.status_code == 200, saved.text
    await assign_member(client, people, project, "pedro")

    body = (await client.get(weather_url(project), headers=people["headers"]["ana"])).json()
    assert body["has_schedule"] is True
    assert ACTIVITIES_LABEL not in body["missing_project_data"]
    days_with_notes = {note["date"] for note in body["advisories"]}
    flagged = body["activities_at_risk"]
    assert {item["date"] for item in flagged} == days_with_notes
    for day_with_note in days_with_notes:
        assert [(item["code"], item["setting"]) for item in flagged if item["date"] == day_with_note] == [("A", "outdoor"), ("B", "likely-outdoor")]

    # The contractor sees the forecast only, as before.
    contractor = (await client.get(weather_url(project), headers=people["headers"]["pedro"])).json()
    assert contractor["advisories"] is None and contractor["activities_at_risk"] is None and contractor["has_schedule"] is None


async def assign_member(client, people, project: str, username: str) -> None:  # noqa: F811
    response = await client.post(f"/api/v1/projects/{project}/members", json={"user_id": people["ids"][username]}, headers=people["headers"]["ana"])
    assert response.status_code == 201, response.text
