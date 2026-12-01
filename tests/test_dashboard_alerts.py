"""Dashboard Alerts: slippage and severe weather across the user's projects.

Thresholds (services/project_alerts.py), the forecast cache (services/weather_service.py) and
GET /api/v1/alerts. Open-Meteo is an httpx mock transport: no test calls the internet.
maria admin, ana manager, juan/rosa site engineers, pedro contractor, nobody pending.
"""

import asyncio
import uuid
from datetime import date, datetime, timezone

import httpx
import pytest
from sqlalchemy import update

from rag_backend.api import routes
from rag_backend.database.models import Project
from rag_backend.main import app
from rag_backend.services.progress import ProjectProgress, SwaAnchor, status_for
from rag_backend.services.project_alerts import heat_conditions, severe_weather, slippage_alert_kind, storm_conditions
from rag_backend.services.weather_advisory import ScheduledActivity, activities_at_risk
from rag_backend.services.weather_service import DAILY_FIELDS, DailyForecast, OpenMeteoClient, WeatherUnavailableError

from test_project_map_weather import LAT, LON, Recorder, _no_sleep, location_url, open_meteo_body, project_with
from test_project_members import people  # noqa: F401


def day(**values) -> DailyForecast:
    base = dict(
        date="2026-11-18", weather_code=3, temperature_max=32.0, temperature_min=24.0, precipitation_sum=0.0,
        precipitation_probability_max=10.0, wind_speed_max=10.0, wind_gusts_max=20.0, apparent_temperature_max=35.0,
    )
    return DailyForecast(**{**base, **values})


# --- Thresholds ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "values, storm",
    [
        ({"wind_speed_max": 61.9}, False),
        ({"wind_speed_max": 62.0}, True),
        ({"wind_gusts_max": 88.9}, False),
        ({"wind_gusts_max": 89.0}, True),
        ({"precipitation_sum": 49.9}, False),
        ({"precipitation_sum": 50.0}, True),
        ({"weather_code": 95, "precipitation_sum": 19.9, "wind_gusts_max": 61.9}, False),  # a thunderstorm alone
        ({"weather_code": 95, "precipitation_sum": 20.0}, True),
        ({"weather_code": 96, "wind_gusts_max": 62.0}, True),
        ({"weather_code": 99, "precipitation_sum": 25.0, "wind_gusts_max": 70.0}, True),
        ({"weather_code": 80, "precipitation_sum": 30.0, "wind_gusts_max": 70.0}, False),  # showers, not a thunderstorm
        ({"wind_speed_max": None, "wind_gusts_max": None, "precipitation_sum": None, "weather_code": None}, False),
    ],
)
def test_storm_thresholds(values, storm) -> None:
    assert bool(storm_conditions(day(**values))) is storm


def test_storm_conditions_say_what_was_forecast() -> None:
    found = storm_conditions(day(wind_speed_max=70.0, wind_gusts_max=95.0, precipitation_sum=72.0, weather_code=95))
    assert found == (
        "Sustained winds up to 70 km/h", "Gusts up to 95 km/h", "Very heavy rain (72 mm forecast)", "Thunderstorm",
    )
    assert storm_conditions(day(weather_code=95, precipitation_sum=22.0)) == ("Thunderstorm with 22 mm of rain",)
    assert storm_conditions(day(weather_code=95, precipitation_sum=25.0, wind_gusts_max=70.0)) == ("Thunderstorm with 25 mm of rain and gusts up to 70 km/h",)


@pytest.mark.parametrize(
    "values, heat",
    [
        ({"apparent_temperature_max": 41.9}, False),
        ({"apparent_temperature_max": 42.0}, True),
        # With a feels-like value the actual high alone does not count.
        ({"apparent_temperature_max": 40.0, "temperature_max": 39.0}, False),
        ({"apparent_temperature_max": None, "temperature_max": 37.9}, False),
        ({"apparent_temperature_max": None, "temperature_max": 38.0}, True),
    ],
)
def test_extreme_heat_thresholds(values, heat) -> None:
    assert bool(heat_conditions(day(**values))) is heat


def test_heat_wording_names_feels_like_not_pagasa() -> None:
    assert heat_conditions(day(apparent_temperature_max=43.5, temperature_max=35.0)) == ("Feels like up to 43.5 °C (heat index); high of 35 °C",)
    assert heat_conditions(day(apparent_temperature_max=None, temperature_max=38.4)) == ("High of 38.4 °C (no feels-like value in the forecast)",)


def test_at_most_one_storm_and_one_heat_alert_per_day() -> None:
    days = [
        day(date="2026-11-18", wind_gusts_max=100.0, precipitation_sum=80.0, apparent_temperature_max=44.0),
        day(date="2026-11-19"),
        day(date="2026-11-20", precipitation_sum=55.0),
    ]
    assert [(item.date, item.kind) for item in severe_weather(days)] == [
        ("2026-11-18", "weather_storm"), ("2026-11-18", "weather_heat"), ("2026-11-20", "weather_storm"),
    ]


def progress(slippage: float, as_of: date = date(2026, 11, 17), swa_date: date | None = None) -> ProjectProgress:
    """Progress figures as of a date; swa_date: the SWA the actual comes from (None: no SWA yet)."""
    swa = SwaAnchor(swa_date, 40.0 + slippage, {}) if swa_date else None
    return ProjectProgress(
        as_of=as_of, weighting="cost", planned_percent=40.0, actual_percent=40.0 + slippage, slippage=slippage, status=status_for(slippage), swa=swa,
    )


@pytest.mark.parametrize(
    "slippage, kind",
    [(-4.99, None), (-5.0, "slippage_behind"), (-14.99, "slippage_behind"), (-15.0, "slippage_critical"), (-30.0, "slippage_critical"), (0.0, None), (6.0, None), (20.0, None)],
)
def test_slippage_uses_the_progress_card_thresholds(slippage, kind) -> None:
    assert slippage_alert_kind(progress(slippage)) == kind


def test_no_progress_means_no_slippage_alert() -> None:
    assert slippage_alert_kind(None) is None


def test_activities_planned_on_a_severe_day_leave_out_finished_work() -> None:
    (storm,) = severe_weather([day(date="2026-11-18", precipitation_sum=60.0)])
    activities = [
        ScheduledActivity("A1", "Concrete pouring of slab", date(2026, 11, 16), date(2026, 11, 20), None, False, False),
        ScheduledActivity("A2", "Excavation", date(2026, 11, 10), date(2026, 11, 20), "outdoor", True, True),  # complete
        ScheduledActivity("A3", "Interior painting", date(2026, 11, 18), date(2026, 11, 18), "indoor", False, False),
        ScheduledActivity("A4", "Roofing", date(2026, 11, 19), date(2026, 11, 25), "outdoor", False, False),  # not that day
    ]
    (found,) = activities_at_risk([storm.as_note()], activities)
    assert (found.code, found.setting, found.risks) == ("A1", "likely-outdoor", ("weather_storm",))
    assert "typhoon / storm conditions forecast" in found.reason


# --- Forecast cache -------------------------------------------------------------------------------


def test_the_forecast_asks_for_gusts_and_feels_like() -> None:
    params = OpenMeteoClient.params(LAT, LON)
    for field in ("wind_gusts_10m_max", "apparent_temperature_max"):
        assert field in DAILY_FIELDS and field in params["daily"]


def stormy_body() -> dict:
    """Day 2 (2026-10-11): thunderstorm with gusts of 95 km/h; day 4: feels like 43 °C."""
    return open_meteo_body(
        wind_gusts_10m_max=[30.0, 95.0, 20.0, 18.0, 25.0, 15.0, 12.0],
        apparent_temperature_max=[36.0, 34.0, 38.0, 43.0, 37.0, 36.0, 35.0],
    )


def test_parse_reads_gusts_and_feels_like() -> None:
    from rag_backend.services.weather_service import parse_forecast

    forecast = parse_forecast(stormy_body())
    assert (forecast.daily[1].wind_gusts_max, forecast.daily[3].apparent_temperature_max) == (95.0, 43.0)
    assert parse_forecast(open_meteo_body()).daily[0].wind_gusts_max is None  # older answers still load


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


async def test_a_forecast_is_reused_up_to_its_max_age_and_the_last_one_kept_on_failure() -> None:
    recorder, clock = Recorder(lambda request: httpx.Response(200, json=stormy_body())), Clock()
    client = OpenMeteoClient(transport=recorder.transport(), clock=clock, wall_clock=lambda: datetime(2026, 11, 17, 1, 0, tzinfo=timezone.utc), sleep=_no_sleep)
    first = await client.forecast_or_last(LAT, LON, max_age=3600)
    clock.now += 1800
    assert (await client.forecast_or_last(LAT, LON, max_age=3600)).forecast is first.forecast
    assert len(recorder.requests) == 1
    clock.now += 1801  # older than an hour: fetched again, and the fetch fails
    recorder.handler = lambda request: httpx.Response(502)
    stale = await client.forecast_or_last(LAT, LON, max_age=3600)
    assert (stale.stale, stale.forecast, stale.fetched_at) == (True, first.forecast, datetime(2026, 11, 17, 1, 0, tzinfo=timezone.utc))
    # The failed refresh: Open-Meteo twice (one retry on 5xx), then MET Norway once.
    assert len(recorder.requests) == 4
    assert [request.url.host for request in recorder.requests[1:]] == ["api.open-meteo.com", "api.open-meteo.com", "api.met.no"]
    with pytest.raises(WeatherUnavailableError):  # the project page never gets an old one
        await client.forecast(LAT, LON)
    with pytest.raises(WeatherUnavailableError):  # no forecast at all for another place
        await client.forecast_or_last(10.0, 120.0, max_age=3600)


async def test_one_fetch_per_place_and_at_most_four_at_once() -> None:
    running, most = [0], [0]

    async def slow(request: httpx.Request) -> httpx.Response:
        running[0] += 1
        most[0] = max(most[0], running[0])
        await asyncio.sleep(0.01)
        running[0] -= 1
        return httpx.Response(200, json=open_meteo_body())

    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return await slow(request)

    client = OpenMeteoClient(transport=httpx.MockTransport(handler))
    same_place = [client.forecast_or_last(LAT, LON, max_age=3600) for _ in range(5)]
    places = [client.forecast_or_last(10.0 + i, 120.0, max_age=3600) for i in range(8)]
    await asyncio.gather(*same_place, *places)
    assert len(requests) == 1 + 8
    assert most[0] <= 4


# --- GET /api/v1/alerts ---------------------------------------------------------------------------


@pytest.fixture
def stormy(client):
    recorder = Recorder(lambda request: httpx.Response(200, json=stormy_body()))
    weather_client = OpenMeteoClient(transport=recorder.transport(), sleep=_no_sleep)
    app.dependency_overrides[routes.get_weather_client] = lambda: weather_client
    return recorder


async def get_alerts(client, people, username: str) -> dict:  # noqa: F811
    response = await client.get("/api/v1/alerts", headers=people["headers"][username])
    assert response.status_code == 200, response.text
    return response.json()


def live(body: dict) -> list[dict]:
    return [alert for alert in body["alerts"] if alert["kind"].startswith(("slippage", "weather"))]


async def test_severe_weather_alerts_name_the_project_day_condition_and_activities(client, people, stormy, monkeypatch) -> None:  # noqa: F811
    project = await project_with(client, people, "PRJ-AL1", coordinates=True, member="pedro")
    planned = [
        ScheduledActivity("C-1", "Concrete pouring of footings", date(2026, 10, 9), date(2026, 10, 12), None, True, False),
        ScheduledActivity("C-2", "Interior painting", date(2026, 10, 11), date(2026, 10, 11), "indoor", False, False),
    ]

    async def scheduled(project, db_session, progress=None):
        return planned

    monkeypatch.setattr(routes, "_scheduled_activities", scheduled)
    for username in ("ana", "pedro"):  # the manager and the project's contractor
        storm, heat = live(await get_alerts(client, people, username))
        assert (storm["kind"], storm["project_id"], storm["project_name"], storm["project_code"]) == ("weather_storm", project, "Project PRJ-AL1", "PRJ-AL1")
        assert storm["title"] == "Typhoon / storm conditions forecast"
        assert storm["weather"]["forecast_date"] == "2026-10-11"
        assert storm["weather"]["conditions"] == ["Gusts up to 95 km/h", "Thunderstorm"]
        assert storm["weather"]["wind_gusts_max"] == 95.0 and storm["weather"]["stale"] is False
        assert [item["code"] for item in storm["weather"]["activities"]] == ["C-1"]  # critical; painting is indoor
        assert storm["status"] == "Forecast for 2026-10-11"
        assert (heat["kind"], heat["weather"]["forecast_date"], heat["weather"]["apparent_temperature_max"]) == ("weather_heat", "2026-10-13", 43.0)
        assert heat["weather"]["activities"] == []  # nothing planned that day
    assert len(stormy.requests) == 1  # the second load reused the forecast


async def test_who_sees_which_projects(client, people, stormy) -> None:  # noqa: F811
    juans = await project_with(client, people, "PRJ-AL2", coordinates=True, member="juan")
    pedros = await project_with(client, people, "PRJ-AL3", coordinates=True, member="pedro")
    seen = lambda body: {alert["project_id"] for alert in live(body)}  # noqa: E731
    assert seen(await get_alerts(client, people, "ana")) == {juans, pedros}  # the manager: every project
    assert seen(await get_alerts(client, people, "juan")) == {juans}
    assert seen(await get_alerts(client, people, "pedro")) == {pedros}
    assert seen(await get_alerts(client, people, "rosa")) == set()  # a site engineer of no project
    for username in ("maria", "nobody"):
        assert (await client.get("/api/v1/alerts", headers=people["headers"][username])).status_code == 403, username
    # Both projects are at the same place: one forecast for all those loads.
    assert len(stormy.requests) == 1


async def test_slippage_alerts_show_the_progress_card_figures(client, people, monkeypatch) -> None:  # noqa: F811
    behind = await project_with(client, people, "PRJ-AL4", coordinates=False, member="juan")
    critical = await project_with(client, people, "PRJ-AL5", coordinates=False, member="juan")
    on_track = await project_with(client, people, "PRJ-AL6", coordinates=False, member="juan")
    figures = {
        behind: (progress(-6.5, swa_date=date(2026, 10, 31)), 12, date(2026, 11, 16)),
        critical: (progress(-17.25, swa_date=date(2026, 10, 31)), 3, date(2026, 11, 2)),
        on_track: (progress(-2.0, swa_date=date(2026, 10, 31)), 20, date(2026, 11, 17)),
    }

    async def load(project, db_session, as_of):
        return figures[str(project.id)]

    monkeypatch.setattr(routes, "load_project_progress", load)
    first, second = live(await get_alerts(client, people, "juan"))
    assert (first["kind"], first["project_id"], first["title"]) == ("slippage_critical", critical, "Critically behind schedule")
    assert first["slippage"] == {
        "as_of": "2026-11-17", "planned_percent": 40.0, "actual_percent": 22.75, "slippage": -17.25,
        "latest_verified_date": "2026-11-02", "verified_logbooks": 3, "latest_swa_date": "2026-10-31",
    }
    # The actual is the SWA's: the detail names it (the logbook dates do not change the actual).
    assert first["detail"] == "Actual: the SWA as of 2026-10-31; it is held until the next SWA is uploaded."
    assert first["status"] == (
        "As of 2026-11-17 the project is critically behind schedule: planned 40%, actual 22.75% (SWA as of 2026-10-31), slippage -17.25%."
    )
    assert (second["kind"], second["project_id"]) == ("slippage_behind", behind)


async def test_no_swa_yet_is_said_plainly(client, people, monkeypatch) -> None:  # noqa: F811
    await project_with(client, people, "PRJ-AL7", coordinates=False)

    async def load(project, db_session, as_of):
        return progress(-40.0), 0, None

    monkeypatch.setattr(routes, "load_project_progress", load)
    (alert,) = live(await get_alerts(client, people, "ana"))
    assert alert["slippage"]["latest_verified_date"] is None and alert["slippage"]["latest_swa_date"] is None
    assert alert["detail"] == "No SWA uploaded yet: the actual progress comes only from the SWA the Manager uploads."


async def test_a_weather_failure_keeps_the_other_alerts(client, people, stormy, monkeypatch) -> None:  # noqa: F811
    project = await project_with(client, people, "PRJ-AL8", coordinates=True)
    stormy.handler = lambda request: httpx.Response(502)

    async def load(project, db_session, as_of):
        return progress(-20.0), 5, date(2026, 11, 16)

    monkeypatch.setattr(routes, "load_project_progress", load)
    body = await get_alerts(client, people, "ana")
    assert [alert["kind"] for alert in live(body)] == ["slippage_critical"]
    assert body["weather_unavailable"] == [{"project_id": project, "project_name": "Project PRJ-AL8", "project_code": "PRJ-AL8"}]


async def test_completed_and_unlocated_projects_get_no_live_alerts(client, people, stormy, session_factory, monkeypatch) -> None:  # noqa: F811
    done = await project_with(client, people, "PRJ-AL9", coordinates=True)
    unlocated = await project_with(client, people, "PRJ-AL10", coordinates=False)
    async with session_factory() as session:
        await session.execute(update(Project).where(Project.id == uuid.UUID(done)).values(status="completed"))
        await session.commit()

    async def load(project, db_session, as_of):
        return progress(0.0), 1, date(2026, 11, 17)

    monkeypatch.setattr(routes, "load_project_progress", load)
    assert live(await get_alerts(client, people, "ana")) == []
    assert stormy.requests == []  # the completed project's forecast is not even fetched
    response = await client.patch(location_url(unlocated), json={"latitude": LAT, "longitude": LON}, headers=people["headers"]["ana"])
    assert response.status_code == 200
    assert {alert["project_id"] for alert in live(await get_alerts(client, people, "ana"))} == {unlocated}


async def test_the_most_urgent_alerts_come_first(client, people, stormy, monkeypatch) -> None:  # noqa: F811
    critical = await project_with(client, people, "PRJ-AL11", coordinates=False)
    behind = await project_with(client, people, "PRJ-AL12", coordinates=True)
    figures = {critical: (progress(-16.0), 4, date(2026, 11, 16)), behind: (progress(-5.0), 4, date(2026, 11, 16))}

    async def load(project, db_session, as_of):
        return figures[str(project.id)]

    monkeypatch.setattr(routes, "load_project_progress", load)
    kinds = [alert["kind"] for alert in live(await get_alerts(client, people, "ana"))]
    assert kinds == ["slippage_critical", "weather_storm", "weather_heat", "slippage_behind"]
