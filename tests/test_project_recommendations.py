"""AI construction recommendations: grounded in the project's own data, checked, never saved.

Gemini is replaced by a fake model and Open-Meteo by an httpx mock transport, so no test
calls the internet. maria admin, ana manager, juan/rosa site engineers, pedro contractor,
nobody pending.
"""

from datetime import date, datetime, timezone

import httpx
import pytest
from sqlalchemy import func, select

from rag_backend.api import routes
from rag_backend.database.models import DocumentMetadata, Project
from rag_backend.main import app
from rag_backend.services.project_context import MISSING_DATA, build_project_context
from rag_backend.services.recommendation_service import (
    SYSTEM_PROMPT,
    LlmRecommendation,
    LlmRecommendationSet,
    RecommendationEngine,
    check_recommendation,
    facts_prompt,
)
from rag_backend.services.weather_service import OpenMeteoClient, parse_forecast

from test_project_map_weather import LAT, LON, Recorder, location_url, open_meteo_body, project_with
from test_project_members import create_project, people  # noqa: F401


class FakeModel:
    """Stands in for ChatGoogleGenerativeAI: records the prompt and returns a fixed answer."""

    def __init__(self, answer):
        self.answer = answer
        self.calls: list[list] = []
        self.schemas: list = []

    def with_structured_output(self, schema):
        self.schemas.append(schema)
        model = self

        class Runnable:
            def invoke(self, messages):
                model.calls.append(messages)
                if isinstance(model.answer, Exception):
                    raise model.answer
                return model.answer

        return Runnable()


def answer(*items: dict, limitations=()) -> LlmRecommendationSet:
    return LlmRecommendationSet(recommendations=[LlmRecommendation(**item) for item in items], limitations=list(limitations))


GROUNDED = dict(
    title="Plan indoor work for heavy rain on 2026-10-10",
    recommendation="Rain of 25.4 mm with a 90% chance is forecast; consider protecting materials and planning indoor work.",
    category="weather",
    priority="high",
    basis=["W1"],
)
INVENTED_ACTIVITY_NUMBER = dict(
    title="Formworks are behind schedule",
    recommendation="Formworks are at 45% accomplishment; review the crew.",
    category="schedule",
    priority="high",
    basis=["S1"],
)
UNKNOWN_FACT = dict(title="Check costs", recommendation="Review the budget.", category="data", priority="low", basis=["C1"])
NO_BASIS = dict(title="Be careful", recommendation="Work safely.", category="safety", priority="low", basis=[])


@pytest.fixture
def weather(client):
    recorder = Recorder(lambda request: httpx.Response(200, json=open_meteo_body()))
    weather_client = OpenMeteoClient(transport=recorder.transport())
    app.dependency_overrides[routes.get_weather_client] = lambda: weather_client
    return recorder


@pytest.fixture
def model(client):
    fake = FakeModel(answer(GROUNDED, limitations=["Activity-level advice needs PERT-CPM activity data."]))
    engine = RecommendationEngine(fake, model_name="fake-gemini")
    app.dependency_overrides[routes.get_recommendation_engine] = lambda: engine
    return fake


def url(project: str) -> str:
    return f"/api/v1/projects/{project}/recommendations"


async def record_counts(session_factory) -> tuple[int, int]:
    async with session_factory() as session:
        projects = (await session.execute(select(func.count()).select_from(Project))).scalar_one()
        documents = (await session.execute(select(func.count()).select_from(DocumentMetadata))).scalar_one()
        return int(projects), int(documents)


# --- The endpoint ---------------------------------------------------------------------------------


async def test_recommendations_use_project_data_and_cite_it(client, people, weather, model) -> None:  # noqa: F811
    project = await project_with(client, people, "PRJ-R1", coordinates=True, member="juan")
    response = await client.post(url(project), headers=people["headers"]["juan"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "ok"
    assert body["model"] == "fake-gemini"
    assert body["recommendations"] == [{**GROUNDED}]
    assert body["withheld"] == 0
    assert body["limitations"] == ["Activity-level advice needs PERT-CPM activity data."]
    ids = [fact["id"] for fact in body["facts"]]
    assert ids == ["P1", "S1", "B1", "W0", "W1", "W2", "W3", "W4", "W5", "W6", "W7"]
    assert body["weather_status"] == "ok"
    assert [item["key"] for item in body["missing_data"]] == ["pert_cpm_activities", "daily_logbook", "accomplishment", "costs"]
    assert "Decision support only" in body["disclaimer"]

    # The model saw the project's facts (from the database and the forecast) and the missing data.
    (messages,) = model.calls
    system, human = messages[0].content, messages[1].content
    assert "Never invent activities" in system
    assert "[W1] (Forecast 2026-10-10) Forecast for 2026-10-10: Slight rain" in human
    assert "rain 25.4 mm, chance of rain 90%" in human
    assert "[P1] (Project record) Project Project PRJ-R1 (PRJ-R1) at Tuguegarao City (site coordinates 17.6132, 121.727); status: planning." in human
    assert "This is calendar time only, not actual progress." in human
    assert "No PERT-CPM baseline has been uploaded for this project." in human
    assert "Daily Log Book entries" in human
    assert model.schemas == [LlmRecommendationSet]


async def test_ungrounded_recommendations_are_withheld(client, people, weather, model) -> None:  # noqa: F811
    model.answer = answer(GROUNDED, INVENTED_ACTIVITY_NUMBER, UNKNOWN_FACT, NO_BASIS)
    project = await project_with(client, people, "PRJ-R2", coordinates=True)
    body = (await client.post(url(project), headers=people["headers"]["ana"])).json()
    assert [item["title"] for item in body["recommendations"]] == [GROUNDED["title"]]
    assert body["withheld"] == 3


async def test_no_model_call_without_weather_or_construction_data(client, people, weather, model) -> None:  # noqa: F811
    project = await project_with(client, people, "PRJ-R3", coordinates=False)
    body = (await client.post(url(project), headers=people["headers"]["maria"])).json()
    assert body["status"] == "insufficient-data"
    assert body["recommendations"] == []
    assert body["weather_status"] == "no-coordinates"
    assert [fact["id"] for fact in body["facts"]] == ["P1", "S1", "B1"]
    assert len(body["missing_data"]) == 4
    assert model.calls == [] and weather.requests == []


async def test_weather_failure_means_no_model_call(client, people, weather, model) -> None:  # noqa: F811
    weather.handler = lambda request: httpx.Response(503)
    project = await project_with(client, people, "PRJ-R4", coordinates=True)
    body = (await client.post(url(project), headers=people["headers"]["maria"])).json()
    assert body["status"] == "insufficient-data"
    assert body["weather_status"] == "unavailable"
    assert model.calls == []


async def test_model_failure_is_reported_not_invented(client, people, weather, model) -> None:  # noqa: F811
    model.answer = RuntimeError("quota exceeded")
    project = await project_with(client, people, "PRJ-R5", coordinates=True)
    response = await client.post(url(project), headers=people["headers"]["maria"])
    assert response.status_code == 503
    assert response.json() == {"detail": "AI recommendations could not be generated right now. Please try again later."}


async def test_same_data_reuses_the_answer(client, people, weather, model) -> None:  # noqa: F811
    project = await project_with(client, people, "PRJ-R6", coordinates=True)
    first = (await client.post(url(project), headers=people["headers"]["maria"])).json()
    second = (await client.post(url(project), headers=people["headers"]["ana"])).json()
    assert len(model.calls) == 1
    assert (first["reused"], second["reused"]) == (False, True)
    assert second["recommendations"] == first["recommendations"]


async def test_recommendations_change_nothing(client, people, weather, model, session_factory) -> None:  # noqa: F811
    project = await project_with(client, people, "PRJ-R7", coordinates=True)
    before_detail = (await client.get(f"/api/v1/projects/{project}", headers=people["headers"]["maria"])).json()
    before_counts = await record_counts(session_factory)
    assert (await client.post(url(project), headers=people["headers"]["maria"])).status_code == 200
    assert (await client.get(f"/api/v1/projects/{project}", headers=people["headers"]["maria"])).json() == before_detail
    assert await record_counts(session_factory) == before_counts


async def test_recommendation_access(client, people, weather, model) -> None:  # noqa: F811
    project = await project_with(client, people, "PRJ-R8", coordinates=True, member="pedro")
    # Contractors and pending users are not given recommendations; signed-out users must sign in.
    assert (await client.post(url(project), headers=people["headers"]["pedro"])).status_code == 403
    assert (await client.post(url(project), headers=people["headers"]["nobody"])).status_code == 403
    assert (await client.post(url(project))).status_code == 401
    # A site engineer who is not a member gets the same answer as a missing project.
    assert (await client.post(url(project), headers=people["headers"]["rosa"])).status_code == 404
    assert (await client.post(url("00000000-0000-4000-8000-000000000000"), headers=people["headers"]["maria"])).status_code == 404
    assert model.calls == [] and weather.requests == []


# --- The project facts -------------------------------------------------------------------------------


def make_project(**values) -> Project:
    base = dict(
        project_code="PRJ-F", name="Science Building", location="Tuguegarao City", latitude=LAT, longitude=LON,
        start_date=date(2026, 1, 5), end_date=date(2026, 12, 20), status="ongoing",
    )
    base.update(values)
    return Project(**base)


def test_schedule_fact_is_calendar_time_not_progress() -> None:
    context = build_project_context(make_project(), None, None, weather_status="no-coordinates", today=date(2026, 10, 10))
    schedule = next(fact for fact in context.facts if fact.id == "S1")
    assert "(349 calendar days). Today is 2026-10-10. 278 days have passed and 71 days remain (80% of the planned duration)" in schedule.text
    assert schedule.text.endswith("This is calendar time only, not actual progress.")
    before = build_project_context(make_project(), None, None, weather_status="ok", today=date(2026, 1, 1))
    assert "The planned start is in 4 days." in before.facts[1].text
    after = build_project_context(make_project(), None, None, weather_status="ok", today=date(2026, 12, 25))
    assert "The planned end date passed 5 days ago" in after.facts[1].text


def test_baseline_fact_says_contents_are_not_data() -> None:
    baseline = DocumentMetadata(filename="pert-cpm.pdf", upload_date=datetime(2026, 10, 1, tzinfo=timezone.utc))
    context = build_project_context(make_project(), baseline, None, weather_status="ok", today=date(2026, 10, 10))
    assert context.facts[2].text.startswith("A PERT-CPM baseline file (pert-cpm.pdf) was uploaded on 2026-10-01.")
    assert "not available as data" in context.facts[2].text


def test_weather_facts_keep_clear_sky_and_exact_values() -> None:
    body = open_meteo_body(weather_code=[0, 95, 2, 3, 80, 0, 1])
    context = build_project_context(make_project(), None, parse_forecast(body), weather_status="ok", today=date(2026, 10, 10))
    w1 = next(fact for fact in context.facts if fact.id == "W1")
    assert w1.text == "Forecast for 2026-10-10: Clear sky, high 31.2 °C, low 24.1 °C, rain 25.4 mm, chance of rain 90%, max wind 22 km/h."
    assert context.has_actionable_data()


def test_every_missing_item_names_the_integration_needed() -> None:
    assert {item.key for item in MISSING_DATA} == {"pert_cpm_activities", "daily_logbook", "accomplishment", "costs"}
    for item in MISSING_DATA:
        assert item.reason and item.integration_needed


# --- The grounding check -------------------------------------------------------------------------------


def grounded_context():
    return build_project_context(make_project(), None, parse_forecast(open_meteo_body()), weather_status="ok", today=date(2026, 10, 10))


def test_check_accepts_values_from_the_cited_facts() -> None:
    assert check_recommendation(LlmRecommendation(**GROUNDED), grounded_context()) is None
    small = dict(GROUNDED, recommendation="Over the next 2 days, consider covering materials.")
    assert check_recommendation(LlmRecommendation(**small), grounded_context()) is None


@pytest.mark.parametrize(
    ("item", "reason"),
    [
        (NO_BASIS, "cites no project facts"),
        (UNKNOWN_FACT, "cites unknown facts C1"),
        (INVENTED_ACTIVITY_NUMBER, "uses the value 45"),
        (dict(GROUNDED, recommendation="About 25 mm of rain is forecast."), "uses the value 25"),  # rounded, not copied
        (dict(GROUNDED, basis=["W3"]), "uses the value 25.4"),  # the number is from another day's fact
    ],
    ids=["no-basis", "unknown-fact", "invented-percentage", "rounded-value", "wrong-fact"],
)
def test_check_rejects_untraceable_recommendations(item, reason) -> None:
    assert reason in check_recommendation(LlmRecommendation(**item), grounded_context())


def test_prompt_contains_only_facts_and_missing_data() -> None:
    prompt = facts_prompt(grounded_context())
    assert prompt.startswith("Project facts (the only permitted source):")
    assert "Data that is NOT available for this project" in prompt
    assert "do not answer questions" in SYSTEM_PROMPT
    assert "never say that work is stopped, cancelled or rescheduled" in SYSTEM_PROMPT


async def test_location_change_gives_new_facts(client, people, weather, model) -> None:  # noqa: F811
    project = await project_with(client, people, "PRJ-R9", coordinates=True)
    await client.post(url(project), headers=people["headers"]["maria"])
    await client.patch(location_url(project), json={"latitude": 16.0, "longitude": 120.5}, headers=people["headers"]["ana"])  # managers set the location
    await client.post(url(project), headers=people["headers"]["maria"])
    assert len(model.calls) == 2  # new coordinates -> new forecast request and a new answer
    assert len(weather.requests) == 2
