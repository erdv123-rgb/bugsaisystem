"""DSS documents (Stage 4): the Daily Memo (nine types) and the Catch-up Plan Memorandum, generated
in the background from the project's verified data (the Stage 3 retriever and the progress computed
in code, or the verified logbook of the date and the manager's notes), checked silently against
the facts they cite, previewed and edited by the manager as the letter itself, and sent to a
contractor member. No fact ID, fact or check result is ever shown; they are kept for audit. Only
the manager sees the memoranda (site engineers and admins are refused).

The project (PRJ-LOG, from test_project_records.records_setup) has A1 "Excavation for footings"
(10 days, 2026-01-05..01-14) and B2 "Pouring of footing concrete" (5 days after A1). Logbook 01-10 is
verified with line 0 approved as A1; logbook 01-12 is verified with no approved line; 01-13 is not
verified. Each verified logbook (test_daily_logbooks.sample_answer) has CL No. 0045, the weather
7-8 A.M. fair and 1-2 P.M. rainy shower, the manpower Laborer 18, Mason 4 and Steel Man 5, one Dump
Truck (2 units, operational) and the concern "Issues/ Risk: Afternoon rain.". ana manager, juan
(member) and rosa (not a member) site engineers, pedro contractor member, maria admin, nobody
pending. Gemini is a fake (FakeModel); the embeddings and reranker are fakes.
"""

import logging
import re
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from langchain_core.documents import Document
from langchain_core.messages import AIMessage
from sqlalchemy import select, update

from conftest import audit_log, gemini_reply, login, real_model_replying
from google.api_core.exceptions import DeadlineExceeded

from rag_backend.api import routes
from rag_backend.config.settings import Settings
from rag_backend.database.models import ContractorNotification, DailyLogbook, DssDocument, Project, ProjectLetter
from rag_backend.database.repositories import UserRepository
from rag_backend.main import app
from rag_backend.services import local_time
from rag_backend.services.auth_service import hash_password
from rag_backend.services.daily_memos import (
    NO_CONCERNS,
    NO_EQUIPMENT,
    NO_MANPOWER,
    NO_WEATHER,
    NOTES_REQUIRED,
    MemoInput,
    memo_facts,
    render_memo,
)
from rag_backend.services.dss_documents import (
    CHECK_FAILED,
    GENERATION_STOPPED,
    CATCH_UP_MAX_OUTPUT_TOKENS,
    LETTERHEAD,
    MAX_MEASURE_ACTIVITIES,
    NO_WORK_APPROVED,
    CatchUpInput,
    CitedText,
    DssGenerationError,
    DssWriter,
    Fact,
    LlmCatchUpMeasure,
    LlmCatchUpPlan,
    LlmDailyMemorandum,
    NothingToGenerateError,
    catch_up_row,
    check_limitation,
    check_text,
    catch_up_facts,
    cited_ids,
    last_name,
    letter_header,
    long_date,
    salutation,
    target_documents,
    target_sentence,
    without_citations,
)
from rag_backend.services.llm_service import single_attempt_chat_model
from rag_backend.services.project_index import ProjectIndexer
from rag_backend.services.project_records import clock, weather_ranges
from rag_backend.services.progress import ApprovedMatch, PlannedActivity, SwaAnchor, project_progress
from rag_backend.services.roles import MEMO_TYPES
from rag_backend.services.weather_service import DailyForecast, Forecast, WeatherUnavailableError

from test_daily_logbooks import FakeModel, model, project_id, storage  # noqa: F401
from test_logbook_matching import FakeGeminiClient
from test_project_members import people  # noqa: F401
from test_project_records import embedder, records_setup, store  # noqa: F401
from test_progress_api import save_activities

DAILY_ANSWER = LlmDailyMemorandum(
    recommendations=[CitedText(text="Consider reviewing the excavation for footings against its plan with the site engineer.", basis=["P0", "M1"])],
    limitations=["Consider recording the crew on every logbook."],
)
FACT_ID = re.compile(r"\[[A-Z]\d+")
CANNOT_CREATE = "The letter could not be created. Try again."


def catch_up_answer(*codes_and_facts: tuple[str, str]) -> LlmCatchUpPlan:
    return LlmCatchUpPlan(
        measures=[
            LlmCatchUpMeasure(activity_code=code, measures=f"Consider adding a crew or working longer hours on {code}.", basis=[fact_id])
            for code, fact_id in codes_and_facts
        ]
    )


def answer(text: str, *basis: str) -> LlmDailyMemorandum:
    return LlmDailyMemorandum(recommendations=[CitedText(text=text, basis=list(basis))])


@pytest.fixture
def writer(client):
    """The fake Gemini writing the documents (its answer may be changed per test)."""
    fake = FakeModel(DAILY_ANSWER)
    app.dependency_overrides[routes.get_dss_writer] = lambda: DssWriter(fake, model_name="fake-gemini")
    return fake


def memoranda_url(project) -> str:
    return f"/api/v1/projects/{project}/memoranda"


async def generate(client, headers, project, **payload):
    return await client.post(memoranda_url(project), headers=headers, json=payload)


async def generated(client, people, project, **payload) -> dict:
    """Generate as ana (the background run finishes before the client gets the answer) and read it."""
    started = await generate(client, people["headers"]["ana"], project, **payload)
    assert started.status_code == 202, started.text
    assert started.json()["status"] == "generating"
    document = await client.get(f"{memoranda_url(project)}/{started.json()['id']}", headers=people["headers"]["ana"])
    assert document.status_code == 200, document.text
    return document.json()


async def daily(client, people, project, memo_type: str = "site_report", memo_date: str = "2026-01-10", **payload) -> dict:
    return await generated(client, people, project, kind="daily_memorandum", memo_type=memo_type, memo_date=memo_date, **payload)


async def stored(session_factory, document_id: str) -> DssDocument:
    """The document as kept in the database (with the audit data the API never returns)."""
    async with session_factory() as session:
        document = await session.get(DssDocument, uuid.UUID(document_id))
        assert document is not None
        return document


def fact(document: DssDocument, fact_id: str) -> dict:
    return next(item for item in document.facts if item["id"] == fact_id)


def flat(text: str) -> str:
    """The text with its line wrapping undone."""
    return " ".join(text.split())


def assert_nothing_hidden_is_shown(body: dict) -> None:
    """The API returns the letter only: no facts, no structured content, no fact IDs."""
    assert not {"facts", "content", "cited_body"} & set(body)
    for key in ("body", "letter", "header"):
        assert not FACT_ID.search(body.get(key) or ""), key


async def change_logbook(session_factory, store, embedder, project, log_date: date, **values) -> None:
    """Change sections of a verified logbook's values (to test what the memo types need), and
    bring the project records up to date as the logbook edit does."""
    async with session_factory() as session:
        logbook = (await session.execute(
            select(DailyLogbook).where(DailyLogbook.project_id == uuid.UUID(project), DailyLogbook.log_date == log_date)
        )).scalar_one()
        logbook.reviewed_data = {**logbook.reviewed_data, **values}
        await session.commit()
    await ProjectIndexer(store, embedder, session_factory, routes.load_project_progress).sync_project(project)


# --- Daily Site Report (type 1) ----------------------------------------------------------------------


async def test_the_site_report_reports_progress_as_of_its_date(client, people, project_id, model, embedder, store, writer, session_factory) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    body = await daily(client, people, project_id)

    assert body["status"] == "draft", body["error"]
    assert (body["kind"], body["memo_type"], body["memo_date"], body["as_of"]) == ("daily_memorandum", "site_report", "2026-01-10", "2026-01-10")
    assert body["title"] == "Daily Site Report / Daily Accomplishment Report"
    assert body["subject"] == "Daily Site Report / Daily Accomplishment Report for 10 January 2026"
    assert_nothing_hidden_is_shown(body)

    # The progress is computed as of the memo date, not today (the retrieved progress records,
    # which are as of today, are not among the facts kept for audit).
    async with session_factory() as session:
        project = await session.get(Project, uuid.UUID(project_id))
        progress, _, _ = await routes.load_project_progress(project, session, date(2026, 1, 10))
    document = await stored(session_factory, body["id"])
    p0 = fact(document, "P0")
    assert p0["source"] == "computed" and p0["date"] == "2026-01-10"
    assert p0["text"].startswith(f"As of 2026-01-10, project PRJ-LOG: planned {progress.planned_percent:g}%, actual {progress.actual_percent:g}%")
    assert not any(item["source"] in ("project_progress", "activity_progress") for item in document.facts)
    a1 = next(item for item in document.facts if item["id"].startswith("P") and item["activity_code"] == "A1")
    assert a1["text"].startswith("As of 2026-01-10, activity A1 (Excavation for footings)") and "actual 10%" in a1["text"]
    assert "(the SWA as of 2026-01-10)" in p0["text"]  # the actual is the SWA's
    today = local_time.today().isoformat()
    assert not any(today in item["text"] for item in document.facts if item["source"] == "computed")
    match = next(item for item in document.facts if item["source"] == "line_match")
    assert match["id"] == "M1" and match["record_id"] and match["retrieval"] == "required"

    # The body: the opening paragraph, four short sections and the Notes, without fact IDs; the
    # cited text is kept.
    opening, rest = body["body"].split("\n\n", 1)
    assert flat(opening) == "Please find below the Daily Site Report / Daily Accomplishment Report for 10 January 2026, prepared from the verified Daily Logbook of that date."
    assert rest.startswith("Work accomplished on 10 January 2026:\n")
    text = flat(body["body"])
    assert '"A1 excavation of footings" - activity A1 (Excavation for footings)' in text
    for heading in (
        "Work accomplished on 10 January 2026:", "Progress status as of 10 January 2026:",
        "Late or critical activities (as of 10 January 2026):", "Instructions and recommendations:", "Notes:",
    ):
        assert heading in text
    assert "Activities planned" not in text  # that is the Site Instruction Memo's
    assert f"Planned {progress.planned_percent:g}%, actual {progress.actual_percent:g}%" in text
    assert "1. Consider reviewing the excavation for footings against its plan with the site engineer. Notes:" in text
    assert "Consider recording the crew on every logbook." in text
    assert "[M1, P0]" in flat(document.cited_body) and document.body == body["body"] == without_citations(document.cited_body)
    assert document.content["memo_type"] == "site_report" and document.notes is None

    # The head: letterhead, date, inside address (the only contractor member, who has no full
    # name here), subject and salutation; no sender, username or e-mail.
    header = body["header"]
    assert [line.strip() for line in header.split("\n")[:4]] == list(LETTERHEAD)
    assert "\n\nContractor\nProject PRJ-LOG\nProject code: PRJ-LOG\n\n" in header
    assert header.endswith("\n\nSubject: Daily Site Report / Daily Accomplishment Report for 10 January 2026\n\nDear Sir/Madam:")
    # The signature block is the office's (ECO_OFFICE_NAME, ECO_OFFICIAL_EMAIL), not the manager's.
    closing = "Respectfully yours,\n\n\nEngineering and Construction Office\neco@example.edu.ph"
    assert body["letter"] == f"{header}\n\n{body['body']}\n\n{closing}"  # the preview of the contractor's letter
    assert not re.search(r"\b(ana|pedro)\b", body["letter"])
    assert body["recipient_username"] == "pedro" and body["can_edit"] is True
    # The AI was given the facts and asked for one call only.
    assert len(writer.calls) == 1 and "[P0] As of 2026-01-10" in writer.calls[0][1].content
    assert "Daily Site Report / Daily Accomplishment Report" in writer.calls[0][0].content


async def test_a_date_without_approved_work_says_so(client, people, project_id, model, embedder, store, writer) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    writer.answer = answer("Consider reviewing the pending lines.", "P0")
    body = await daily(client, people, project_id, memo_date="2026-01-12")
    assert body["status"] == "draft", body["error"]
    assert f"\n\nWork accomplished on 12 January 2026:\n{NO_WORK_APPROVED}\n\n" in body["body"]


@pytest.mark.parametrize(("payload", "detail"), [
    ({"memo_type": "site_report", "memo_date": "2026-01-13"}, "This date has no verified Daily Logbook."),  # under review
    ({"memo_type": "site_report", "memo_date": "2026-01-11"}, "This date has no verified Daily Logbook."),  # no logbook
    ({"memo_type": "site_report"}, "Choose the date of a verified Daily Logbook."),
    ({"memo_date": "2026-01-10"}, "Choose the type of the Daily Memo."),
])
async def test_a_daily_memo_needs_its_type_and_a_verified_logbook_date(client, people, project_id, model, embedder, store, writer, payload, detail) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    response = await generate(client, people["headers"]["ana"], project_id, kind="daily_memorandum", **payload)
    assert (response.status_code, response.json()["detail"]) == (422, detail)
    assert writer.calls == []


async def test_an_unknown_memo_type_is_refused(client, people, project_id, writer) -> None:  # noqa: F811
    response = await generate(client, people["headers"]["ana"], project_id, kind="daily_memorandum", memo_type="gossip", memo_date="2026-01-10")
    assert response.status_code == 422
    assert MEMO_TYPES == ("site_report", "manpower", "equipment", "materials", "safety", "weather", "site_instruction", "quality", "incident")


# --- Site Instruction Memo (type 7) --------------------------------------------------------------------


async def test_the_site_instruction_memo_gives_the_progress_and_the_next_days(client, people, project_id, model, embedder, store, writer, session_factory) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    writer.answer = answer("Consider preparing the formworks for the pouring of footing concrete.", "A2")
    body = await daily(client, people, project_id, memo_type="site_instruction")
    assert body["status"] == "draft", body["error"]
    assert body["subject"] == "Site Instruction Memo for 10 January 2026"
    text = flat(body["body"])
    for heading in (
        "Progress status as of 10 January 2026:", "Late or critical activities (as of 10 January 2026):",
        "Activities planned for the next 7 days (11 January 2026 to 17 January 2026):", "Site instructions:",
    ):
        assert heading in text
    assert "Work accomplished" not in text and "Notes:" not in text  # no limitation: no Notes section
    assert "- A1 Excavation for footings: planned 2026-01-05 to 2026-01-14" in text and "- B2 Pouring of footing concrete: planned 2026-01-15 to 2026-01-19" in text
    assert "1. Consider preparing the formworks for the pouring of footing concrete." in text
    assert_nothing_hidden_is_shown(body)
    assert "Site Instruction Memo" in writer.calls[0][0].content and "'Site instructions'" in writer.calls[0][0].content


# --- The logbook types: Manpower (2), Equipment (3), Weather (6) -----------------------------------------


async def test_the_manpower_report_tables_the_logbooks_manpower(client, people, project_id, model, embedder, store, writer, session_factory) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    queries = len(embedder.queries)
    writer.answer = answer("Consider confirming that the 27 workers recorded cover the footing works.", "W0")
    body = await daily(client, people, project_id, memo_type="manpower", notes="ignored for this type")
    assert body["status"] == "draft", body["error"]
    assert body["subject"] == "Daily Manpower Report for 10 January 2026" and body["notes"] is None
    opening, rest = body["body"].split("\n\n", 1)
    assert flat(opening) == "Please find below the Daily Manpower Report for 10 January 2026, prepared from the verified Daily Logbook of that date."
    assert rest.startswith(
        "Manpower on site on 10 January 2026:\n"
        "Role       Number\n"
        "Laborer        18\n"
        "Mason           4\n"
        "Steel Man       5\n"
        "Total          27\n\n"
        "Remarks:\n"
        "1. Consider confirming that the 27 workers recorded cover the footing works."
    )
    assert_nothing_hidden_is_shown(body)
    document = await stored(session_factory, body["id"])
    assert fact(document, "W0")["text"] == "Manpower on 2026-01-10 (verified Daily Logbook): 27 workers in total in 3 roles."
    assert [item["id"] for item in document.facts] == ["D0", "W0", "W1", "W2", "W3"]  # from the retrieved records, no embedding search
    assert "Laborer        18 [W1]" in document.cited_body and document.notes is None
    assert fact(document, "W1")["record_id"] == fact(document, "W3")["record_id"] != fact(document, "D0")["record_id"]  # the section vs the header record
    assert len(embedder.queries) == queries  # no embedding search, no rerank


async def test_the_equipment_report_tables_the_logbooks_equipment(client, people, project_id, model, embedder, store, writer, session_factory) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    writer.answer = answer("The 2 Dump Truck units were operational; consider keeping them on the footing works.", "E1")
    body = await daily(client, people, project_id, memo_type="equipment")
    assert body["status"] == "draft", body["error"]
    assert body["body"].split("\n\n", 1)[1].startswith(
        "Equipment on site on 10 January 2026:\n"
        "Equipment   Units  Status\n"
        "Dump Truck      2  Operational\n"
        "In total 2 units; status by type: operational 1.\n\n"
        "Remarks:\n"
    )
    document = await stored(session_factory, body["id"])
    assert fact(document, "E1")["text"] == "Equipment on 2026-01-10: Dump Truck: 2 units, operational."


async def test_the_weather_report_reads_the_logbooks_weather_clock(client, people, project_id, model, embedder, store, writer, session_factory) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    writer.answer = answer("The rainy shower from 1:00 P.M. to 2:00 P.M. may have slowed the concrete works.", "H1")
    body = await daily(client, people, project_id, memo_type="weather")
    assert body["status"] == "draft", body["error"]
    assert body["subject"] == "Daily Weather Report for 10 January 2026"
    assert body["body"].split("\n\n", 1)[1].startswith(
        "Weather on site on 10 January 2026 (logbook weather clock):\n"
        "- 7:00 A.M. to 8:00 A.M.: Fair\n"
        "- 1:00 P.M. to 2:00 P.M.: Rainy Shower\n"
        "Rain in 1 of the 2 hours recorded.\n\n"
        "Remarks:\n"
    )
    assert "Forecast" not in body["body"]  # a past date: no forecast (decision (a))
    document = await stored(session_factory, body["id"])
    assert fact(document, "H1")["text"] == (
        "Weather on 2026-01-10 (verified Daily Logbook weather clock): 7:00 A.M. to 8:00 A.M. fair; 1:00 P.M. to 2:00 P.M. rainy "
        "shower. 2 hours recorded; rain in 1 of them (rainy shower 1, heavy rain 0)."
    )
    assert "the forecast is only available when the memo date is today" in writer.calls[0][1].content


def test_the_weather_clock_is_merged_into_hour_ranges() -> None:
    data = {"weather": {"am-7": "cloudy", "am-8": "fair", "am-9": "fair", "pm-0": "fair", "pm-4": "heavy_rain", "am-11": "fair"}}
    assert weather_ranges(data) == [(7, 8, "cloudy"), (8, 10, "fair"), (11, 13, "fair"), (16, 17, "heavy_rain")]
    assert (clock(7), clock(12), clock(13), clock(24)) == ("7:00 A.M.", "12:00 P.M.", "1:00 P.M.", "12:00 A.M.")
    assert weather_ranges({}) == []


def test_the_forecast_is_a_fact_only_when_given() -> None:
    forecast = [DailyForecast("2026-10-30", 61, 31.5, 24.0, 5.2, 80.0, 12.0)]
    records = [
        Document(page_content="Verified Daily Logbook of 2026-10-30.", metadata={"record_type": "logbook", "point_id": "p1"}),
        Document(page_content="Weather", metadata={"record_type": "logbook_weather", "point_id": "p2", "ranges": [[7, 8, "fair"]]}),
    ]
    data = MemoInput("PRJ-1", "weather", date(2026, 10, 30), records, forecast=forecast)
    facts = memo_facts(data)
    assert [item.id for item in facts] == ["D0", "H1", "F1"]
    assert facts[2].text == "Forecast (Open-Meteo) for 2026-10-30: 24 to 31.5 °C, rain 5.2 mm, chance of rain up to 80%."
    letter = render_memo(data, facts, [{"text": "Consider covering the cement.", "basis": ["F1"]}], [])
    assert "Forecast: - Forecast (Open-Meteo) for 2026-10-30: 24 to 31.5 °C, rain 5.2 mm, chance of rain up to 80%. [F1] Remarks:" in flat(letter)


async def test_the_forecast_is_read_only_for_todays_date() -> None:
    class Client:
        def __init__(self, result) -> None:
            self.result, self.calls = result, 0

        async def forecast(self, latitude, longitude):
            self.calls += 1
            if isinstance(self.result, Exception):
                raise self.result
            return self.result

    today = local_time.today()
    days = [DailyForecast((today + timedelta(days=n)).isoformat(), 1, 30, 24, 0, 10, 5) for n in (-1, 0, 1)]
    project = Project(project_code="P", name="P", location="X", start_date=today, end_date=today, latitude=8.9, longitude=125.5)
    client = Client(Forecast("Asia/Manila", {}, None, days))
    assert await routes._memo_forecast(project, today - timedelta(days=1), client) == [] and client.calls == 0  # a past date
    assert [day.date for day in await routes._memo_forecast(project, today, client)] == [today.isoformat(), (today + timedelta(days=1)).isoformat()]
    assert await routes._memo_forecast(project, today, Client(WeatherUnavailableError("offline"))) == []
    no_site = Project(project_code="Q", name="Q", location="X", start_date=today, end_date=today)
    assert await routes._memo_forecast(no_site, today, client) == []


@pytest.mark.parametrize(("memo_type", "values", "detail"), [
    ("manpower", {"manpower": {}, "manpowerOthers": []}, NO_MANPOWER),
    ("equipment", {"equipment": {}, "equipmentOthers": []}, NO_EQUIPMENT),
    ("weather", {"weather": {}}, NO_WEATHER),
])
async def test_a_type_needs_its_logbook_section(client, people, project_id, model, embedder, store, writer, session_factory, memo_type, values, detail) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    await change_logbook(session_factory, store, embedder, project_id, date(2026, 1, 10), **values)
    response = await generate(client, people["headers"]["ana"], project_id, kind="daily_memorandum", memo_type=memo_type, memo_date="2026-01-10")
    assert (response.status_code, response.json()["detail"]) == (422, detail)
    assert writer.calls == []


# --- The concern types: Safety (5) and Incident (9), notes optional -----------------------------------


async def test_the_safety_memo_reads_the_logbooks_concerns(client, people, project_id, model, embedder, store, writer, session_factory) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    writer.answer = answer("Consider a toolbox talk on working in the rain before the afternoon pour.", "K1")
    body = await daily(client, people, project_id, memo_type="safety")
    assert body["status"] == "draft", body["error"]
    assert body["subject"] == "Daily Safety Report / Toolbox Meeting Memo for 10 January 2026"
    assert body["body"].split("\n\n", 1)[1].startswith(
        "Concerns recorded in the logbook:\n- Issues/ Risk: Afternoon rain.\n\nSafety instructions:\n"
        "1. Consider a toolbox talk on working in the rain before the afternoon pour."
    )
    assert body["notes"] is None


async def test_the_incident_memo_adds_the_managers_notes(client, people, project_id, model, embedder, store, writer, session_factory) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    notes = "  A worker slipped near footing F-2;\n no injury.  "
    writer.answer = answer("Consider reporting the slip near footing F-2 and keeping the area dry.", "N1")
    body = await daily(client, people, project_id, memo_type="incident", notes=notes)
    assert body["status"] == "draft", body["error"]
    assert body["notes"] == "A worker slipped near footing F-2; no injury."
    opening, rest = body["body"].split("\n\n", 1)
    assert flat(opening).endswith("prepared from the verified Daily Logbook of that date and the project manager's notes.")
    assert rest.startswith(
        "Incident / non-conformance recorded:\n- Issues/ Risk: Afternoon rain.\n"
        "Manager notes: A worker slipped near footing F-2; no injury.\n\nRequired actions:\n"
    )
    document = await stored(session_factory, body["id"])
    assert fact(document, "N1")["text"] == "The project manager's notes: A worker slipped near footing F-2; no injury."
    assert document.notes == "A worker slipped near footing F-2; no injury."


@pytest.mark.parametrize("memo_type", ["safety", "incident"])
async def test_without_concerns_the_notes_are_needed(client, people, project_id, model, embedder, store, writer, session_factory, memo_type) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    await change_logbook(session_factory, store, embedder, project_id, date(2026, 1, 10), concerns={})
    refused = await generate(client, people["headers"]["ana"], project_id, kind="daily_memorandum", memo_type=memo_type, memo_date="2026-01-10")
    assert (refused.status_code, refused.json()["detail"]) == (422, NO_CONCERNS)
    writer.answer = answer("Consider wearing safety shoes on the wet formworks.", "N1")
    body = await daily(client, people, project_id, memo_type=memo_type, notes="Wet formworks near F-3.")
    assert body["status"] == "draft", body["error"]
    assert ":\nNone recorded in the logbook.\nManager notes: Wet formworks near F-3." in body["body"]


# --- The notes types: Materials (4) and Quality / Inspection (8), notes required --------------------------


@pytest.mark.parametrize("memo_type", ["materials", "quality"])
async def test_the_notes_types_need_the_managers_notes(client, people, project_id, model, embedder, store, writer, memo_type) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    for notes in (None, "   "):
        response = await generate(
            client, people["headers"]["ana"], project_id, kind="daily_memorandum", memo_type=memo_type, memo_date="2026-01-10", notes=notes
        )
        assert (response.status_code, response.json()["detail"]) == (422, NOTES_REQUIRED)
    assert writer.calls == []


async def test_the_materials_memo_is_written_only_from_the_notes(client, people, project_id, model, embedder, store, writer, session_factory) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    queries = len(embedder.queries)
    notes = "Delivered 50 bags of cement; 20 bags short. Rebars 16 mm arrive tomorrow."
    writer.answer = answer("Consider confirming the 20 bags of cement still short of the 50 bags ordered.", "N1")
    body = await daily(client, people, project_id, memo_type="materials", notes=notes)
    assert body["status"] == "draft", body["error"]
    assert body["subject"] == "Daily Materials Report / Delivery Memo for 10 January 2026"
    opening, rest = body["body"].split("\n\n", 1)
    assert flat(opening) == "Please find below the Daily Materials Report / Delivery Memo for 10 January 2026, prepared from the project manager's notes."
    assert rest == "Details:\n1. Consider confirming the 20 bags of cement still short of the 50 bags ordered."
    document = await stored(session_factory, body["id"])
    assert [item["id"] for item in document.facts] == ["D0", "N1"] and document.notes == notes
    assert "ONLY from the manager's notes" in writer.calls[0][0].content
    assert len(embedder.queries) == queries


@pytest.mark.parametrize("item", [
    CitedText(text="Consider confirming the 60 bags of cement.", basis=["N1"]),  # a number that is not in the notes
    CitedText(text="Consider checking the delivery of 10 January 2026.", basis=["D0"]),  # not from the notes
])
async def test_a_notes_memo_that_strays_from_the_notes_is_not_shown(client, people, project_id, model, embedder, store, writer, item) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    writer.answer = LlmDailyMemorandum(recommendations=[item])
    body = await daily(client, people, project_id, memo_type="quality", notes="Concrete slump test of footing F-1 passed.")
    assert (body["status"], body["error"], body["body"]) == ("failed", CANNOT_CREATE, None)


# --- Catch-up Plan -------------------------------------------------------------------------------


def _progress(matches, as_of=date(2026, 1, 16), swas=()):
    activities = [
        PlannedActivity("A1", "Excavation", 10, date(2026, 1, 5), date(2026, 1, 14), True, 50, "cu.m.", 50000.0),
        PlannedActivity("B2", "Footing concrete", 5, date(2026, 1, 15), date(2026, 1, 19), True),
    ]
    return project_progress(activities, matches, as_of, swas=swas)


def test_the_catch_up_values_are_computed_in_code() -> None:
    # The SWA of 01-12 puts A1 at 50% (the logbook work days add nothing); B2 not started. As of 01-16.
    swa = SwaAnchor(date(2026, 1, 12), 33.33, {"A1": 50.0})
    progress = _progress([ApprovedMatch("A1", date(2026, 1, day)) for day in range(8, 13)], swas=[swa])
    rows = {row.code: row for row in progress.activities}
    a1 = catch_up_row(rows["A1"], 10, 50000.0, date(2026, 1, 16), "C1")
    assert (a1.planned_percent, a1.actual_percent, a1.slippage) == (100.0, 50.0, -50.0)
    assert (a1.days_left, a1.amount_left) == (5, 25000.0)
    assert a1.calendar_days_to_finish == -2 and a1.required_rate is None  # planned finish 01-14 has passed
    # The SWA rate: 50% over 01-05 (its planned start) .. 01-12 (the SWA) = 8 days, 6.25 a day.
    assert a1.current_rate == 6.25 and a1.forecast_finish == date(2026, 1, 20)
    assert target_sentence(a1) == (
        "Planned finish 2026-01-14 passed 2 calendar days ago, so it can no longer finish on time; at the current rate of 6.25 "
        "percentage points per day since 2026-01-05 it would finish on 2026-01-20."
    )
    b2 = catch_up_row(rows["B2"], 5, None, date(2026, 1, 16), "C2")
    assert (b2.days_left, b2.amount_left, b2.calendar_days_to_finish) == (5, None, 3)
    assert b2.required_rate == 33.33 and b2.current_rate is None  # 100 percentage points in 3 days
    assert target_sentence(b2) == (
        "Planned finish 2026-01-19, 3 calendar days away: finishing on time needs 33.33 percentage points per calendar day; "
        "no work has been recorded on it yet."
    )


def test_remaining_days_use_the_unrounded_actual_percent() -> None:
    # X at 33.333...% on the SWA (shown as 33.33%): 2 days left, not 3.
    activities = [PlannedActivity("X", "Masonry", 3, date(2026, 1, 5), date(2026, 1, 7), False, amount=90.0)]
    progress = project_progress(activities, [], date(2026, 1, 6), swas=[SwaAnchor(date(2026, 1, 5), 33.33, {"X": 100 / 3})])
    row = catch_up_row(progress.activities[0], 3, 90.0, date(2026, 1, 6), "C1")
    assert (row.actual_percent, row.days_left, row.amount_left) == (33.33, 2, 60.0)
    assert row.required_rate == 66.67  # 66.666... percentage points in 1 calendar day


def _table(text: str) -> list[str]:
    """The lines of the behind activities' table (the header and one line per behind activity)."""
    block = text.split("\nCode ", 1)[1].split("\n\n", 1)[0]
    return ["Code " + block.split("\n")[0], *block.split("\n")[1:]]


async def test_the_catch_up_plan_tables_every_behind_activity_with_computed_values(client, people, project_id, model, embedder, store, writer, session_factory) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    writer.answer = catch_up_answer(("B2", "C1"), ("A1", "C2"))  # B2 (slippage -100) is more urgent than A1 (-90)
    body = await generated(client, people, project_id, kind="catch_up_plan")

    assert body["status"] == "draft", body["error"]
    today = local_time.today()
    assert body["as_of"] == today.isoformat() and body["subject"] == f"Catch-up Plan Memorandum as of {long_date(today)}"
    assert body["title"] == "Catch-up Plan Memorandum" and body["memo_type"] is None
    assert_nothing_hidden_is_shown(body)
    document = await stored(session_factory, body["id"])
    rows = {row["code"]: row for row in document.content["rows"]}
    assert list(rows) == ["B2", "A1"] and document.content["targets"] == ["B2", "A1"]
    # A1: 1 work day of 10 (10%); its planned finish 2026-01-14 has passed.
    assert (rows["A1"]["actual_percent"], rows["A1"]["days_left"], rows["A1"]["duration_days"]) == (10.0, 9, 10)
    assert rows["A1"]["calendar_days_to_finish"] == (date(2026, 1, 14) - today).days and rows["A1"]["required_rate"] is None
    assert rows["B2"]["days_left"] == 5 and rows["B2"]["current_rate"] is None
    c2 = fact(document, "C2")
    assert c2["source"] == "computed" and c2["activity_code"] == "A1" and "Remaining (estimated from the actual %): 9 of 10 work days" in c2["text"]
    assert not any(item["source"] in ("project_progress", "activity_progress") for item in document.facts)
    assert any(item["source"] == "activity" for item in document.facts) and any(item["source"] == "line_match" for item in document.facts)

    text = flat(body["body"])
    assert text.startswith("Please find below the Catch-up Plan for the activities of project PRJ-LOG that are behind schedule")
    for heading in (
        f"Current status as of {long_date(today)}:", "Behind activities: The values below are computed by the system.",
        "Proposed catch-up measures (to consider):", "Target recovery:", "Limitations:",
    ):
        assert heading in text
    assert "2 activities are behind schedule or late on the critical path." in text
    assert "1. B2 Pouring of footing concrete: Consider adding a crew or working longer hours on B2." in text
    assert "2. A1 Excavation for footings: Consider adding a crew or working longer hours on A1." in text
    assert f"A1: Planned finish 2026-01-14 passed {(today - date(2026, 1, 14)).days} calendar days ago" in text
    assert "The PERT-CPM has no predecessors" not in text  # B2 depends on A1
    assert "No crew sizes, working hours or equipment plans are stored" in text

    # The audit copy cites every row's computed fact in a Fact column; the letter has neither, and
    # the other columns stay aligned.
    assert {"C1", "C2", "P0"} <= cited_ids(document.cited_body)
    cited_table = _table(document.cited_body)
    fact_column = cited_table[0].index("Fact")
    assert _table(body["body"]) == [line[:fact_column].rstrip() for line in cited_table]
    assert len(_table(body["body"])) == 3  # the header, B2 and A1


async def test_only_the_most_urgent_activities_get_measures(client, people, project_id, model, embedder, store, writer, session_factory, monkeypatch) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    monkeypatch.setattr("rag_backend.services.dss_documents.MAX_MEASURE_ACTIVITIES", 1)
    queries = len(embedder.queries)
    writer.answer = catch_up_answer(("B2", "C1"))
    body = await generated(client, people, project_id, kind="catch_up_plan")
    assert body["status"] == "draft", body["error"]
    document = await stored(session_factory, body["id"])
    assert document.content["targets"] == ["B2"] and [row["code"] for row in document.content["rows"]] == ["B2", "A1"]
    assert "The other 1 behind activities are in the table above; measures are proposed for the 1 most urgent." in flat(body["body"])
    prompt = writer.calls[0][1].content
    assert "Target activities (write one item for each, in this order):\n- B2 (Pouring of footing concrete), computed fact C1" in prompt
    # The AI gets only the target's facts (the table still lists every behind activity, from code),
    # and no similar search is made before the call.
    assert "[C1]" in prompt and "[C2]" not in prompt and "Activity A1" not in prompt
    assert fact(document, "C2")["activity_code"] == "A1" and len(_table(body["body"])) == 3
    assert not any(item["retrieval"] == "similar" for item in document.facts) and len(embedder.queries) == queries
    assert MAX_MEASURE_ACTIVITIES == 5
    # One short measure each, in a capped answer.
    assert "ONE short sentence of at most 30 words" in writer.calls[0][0].content
    assert writer.options[-1] == {"generation_config": {"max_output_tokens": CATCH_UP_MAX_OUTPUT_TOKENS}}


def test_the_ai_is_sent_the_records_of_the_target_activities_only() -> None:
    def record(record_type, **metadata):
        return Document(page_content=record_type, metadata={"record_type": record_type, "point_id": record_type, **metadata})

    documents = [
        record("project"), record("activity", activity_code="B2"), record("line_match", activity_code="A1"),
        record("successor", activity_code="C3", successor_of=["B2"]), record("other_successor", activity_code="D4", successor_of=["A1"]),
        record("similar", activity_code="Z9", for_activity="B2"),
    ]
    kept = [document.page_content for document in target_documents(documents, {"B2"})]
    assert kept == ["project", "activity", "successor", "similar"]
    with pytest.raises(NothingToGenerateError, match="has not been imported"):
        catch_up_facts(CatchUpInput("P", date(2026, 1, 16), documents, None))


# --- The formal letter ---------------------------------------------------------------------------


def test_the_salutation_uses_the_contractors_last_name() -> None:
    assert [last_name(name) for name in ("Daniel Olofernes", "Juan Dela Cruz", "Maria de los Santos", "Jose Rizal Jr.", "Cher", "", None)] == [
        "Olofernes", "Dela Cruz", "de los Santos", "Rizal", "Cher", None, None,
    ]
    assert salutation("Erica Del Carmen") == "Dear Mr./Ms. Del Carmen:" and salutation(None) == "Dear Sir/Madam:"
    header = letter_header(
        project_name="Gent's Dormitory", project_code="25PlU02", recipient_name="Daniel Olofernes", has_recipient=True,
        issued=date(2026, 11, 1), subject="Daily Manpower Report for 31 March 2026",
    )
    assert header.split("\n\n", 1)[1] == (
        "1 November 2026\n\nDaniel Olofernes\nContractor\nGent's Dormitory\nProject code: 25PlU02\n\n"
        "Subject: Daily Manpower Report for 31 March 2026\n\nDear Mr./Ms. Olofernes:"
    )
    assert "Caraga State University".center(72).rstrip() in header


async def test_the_letter_names_the_contractor_by_full_name_only(client, people, project_id, model, embedder, store, writer, session_factory) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    async with session_factory() as session:
        user = await UserRepository(session).get_by_username("pedro")
        user.name = "Pedro Dela Cruz"
        await session.commit()
    body = await daily(client, people, project_id)
    assert "\n\nPedro Dela Cruz\nContractor\nProject PRJ-LOG\n" in body["header"] and body["header"].endswith("Dear Mr./Ms. Dela Cruz:")
    assert "pedro" not in body["letter"] and body["recipient_username"] == "pedro"  # the username only in the data


async def test_a_catch_up_plan_needs_an_activity_behind_schedule(client, people, project_id, writer) -> None:  # noqa: F811
    await save_activities(client, people, project_id)  # a schedule, but no approved work day yet
    response = await generate(client, people["headers"]["ana"], project_id, kind="catch_up_plan")
    assert (response.status_code, response.json()["detail"]) == (422, "No activity is behind schedule, so no Catch-up Plan is needed.")
    bare = await generate(client, people["headers"]["ana"], (await _other_project(client, people)), kind="catch_up_plan")
    assert bare.status_code == 422 and "has not been imported" in bare.json()["detail"]


async def _other_project(client, people) -> str:  # noqa: F811
    from test_project_members import create_project

    return await create_project(client, people["headers"]["ana"], "PRJ-BARE")


# --- The silent check --------------------------------------------------------------------------------


def test_every_number_must_appear_in_a_cited_fact() -> None:
    facts = {
        "P0": Fact("P0", "As of 2026-01-10, project PRJ-LOG: planned 33.33%, actual 10%, slippage -23.33 percentage points.", "computed", "computed"),
        "M1": Fact("M1", 'On 2026-01-10 the line "A1 excavation" was approved as work on activity A1.', "line_match", "required"),
    }
    assert check_text("Actual 10% against 33.33% planned; review it in 2 days.", ["P0"], facts) is None
    assert check_text("Consider the 2026-01-10 work on A1.", ["M1"], facts) is None
    assert "uses the value 60" in check_text("A1 is 60% done.", ["P0"], facts)
    assert "uses the value 33.33" in check_text("33.33% planned.", ["M1"], facts)  # in a fact, but not a cited one
    assert check_text("Review it.", [], facts) == "cites no facts"
    assert check_text("Review it.", ["Z9"], facts) == "cites unknown facts Z9"
    assert check_text("  ", ["P0"], facts) == "is empty"
    assert check_limitation("No crew data for the 2 dates.") is None and "uses the value 45" in check_limitation("45 workers are missing.")
    assert cited_ids("x [M1] y [P0, C12] z [not a cite] [S3]") == {"M1", "P0", "C12", "S3"}
    assert cited_ids("pour. [M1,\n      P0]") == {"M1", "P0"}  # wrapped onto the next line


def test_the_letter_has_no_fact_ids() -> None:
    cited = (
        "1. WORK DONE\n"
        "   - Excavation for footings, gridlines A to C. [M1]\n\n"
        "5. INSTRUCTIONS AND RECOMMENDATIONS\n"
        "   1. Consider reviewing the excavation with the site engineer and the foreman before the pour. [M1,\n"
        "      P0, P2]\n"
        "   2. Consider the [draft] note. [P0]\n\n"
        "2. BEHIND ACTIVITIES\n"
        "   Code  Activity    Planned  Fact\n"
        "   B2    Concrete    100%     [C1]\n"
        "   A1    Excavation  90%      [C10]"
    )
    assert without_citations(cited) == (
        "1. WORK DONE\n"
        "   - Excavation for footings, gridlines A to C.\n\n"
        "5. INSTRUCTIONS AND RECOMMENDATIONS\n"
        "   1. Consider reviewing the excavation with the site engineer and the foreman before the pour.\n"
        "   2. Consider the [draft] note.\n\n"  # only fact IDs are removed
        "2. BEHIND ACTIVITIES\n"
        "   Code  Activity    Planned\n"
        "   B2    Concrete    100%\n"
        "   A1    Excavation  90%"
    )
    assert cited_ids(cited) == {"M1", "P0", "P2", "C1", "C10"}
    assert without_citations("No fact IDs here.") == "No fact IDs here."


@pytest.mark.parametrize("answer", [
    LlmDailyMemorandum(recommendations=[CitedText(text="Consider that A1 is 75% done.", basis=["P0"])]),
    LlmDailyMemorandum(recommendations=[CitedText(text="Consider reviewing A1.", basis=[])]),
    LlmDailyMemorandum(recommendations=[CitedText(text="Consider reviewing A1.", basis=["Q7"])]),
    LlmDailyMemorandum(recommendations=[CitedText(text="Consider reviewing A1.", basis=["P0"])], limitations=["About 45 workers are not recorded."]),
], ids=["invented-number", "no-citation", "unknown-fact", "invented-number-in-limitation"])
async def test_a_letter_that_fails_the_check_is_not_shown(client, people, project_id, model, embedder, store, writer, answer, caplog, session_factory) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    writer.answer = answer
    body = await daily(client, people, project_id)
    assert (body["status"], body["error"]) == ("failed", CANNOT_CREATE) and CHECK_FAILED == CANNOT_CREATE
    assert body["body"] is None and body["header"] is None and body["letter"] is None
    assert any("Generating daily_memorandum/site_report" in record.message and "failed" in record.message for record in caplog.records)
    document = await stored(session_factory, body["id"])
    assert document.body is None and document.cited_body is None  # nothing kept from a failed answer


async def test_a_catch_up_measure_must_be_for_a_target_and_cite_its_fact(client, people, project_id, model, embedder, store, writer) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    writer.answer = catch_up_answer(("A1", "P0"))  # does not cite its fact C2
    assert (await generated(client, people, project_id, kind="catch_up_plan"))["error"] == CANNOT_CREATE
    writer.answer = catch_up_answer(("Z9", "C1"))  # not a target activity
    assert (await generated(client, people, project_id, kind="catch_up_plan"))["error"] == CANNOT_CREATE


# --- Background status and errors --------------------------------------------------------------------


@pytest.mark.parametrize(("error", "message"), [
    (RuntimeError("504 Deadline expired before operation could complete."), "The service was too slow. Try again."),
    (RuntimeError("429 ResourceExhausted: quota exceeded"), "Today's usage limit has been reached. Try again tomorrow."),
    (RuntimeError("connection reset"), "The service is unavailable right now. Try again later."),
    # The text Gemini answered on 2026-10-29 (25PlU02).
    (RuntimeError("ServiceUnavailable: 503 This model is currently experiencing high demand. Spikes in demand are usually temporary. "
                  "Please try again later."), "The service is unavailable right now. Try again later."),
], ids=["504", "429", "unavailable", "503-high-demand"])
async def test_ai_errors_are_shown_in_plain_language(client, people, project_id, model, embedder, store, writer, error, message) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    writer.answer = error
    body = await daily(client, people, project_id, memo_type="manpower")
    assert (body["status"], body["error"]) == ("failed", message)
    assert len(writer.calls) == 1  # no hidden retry


async def test_our_own_timeout_is_shown_as_too_slow(client, people, project_id, model, embedder, store) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    slow = FakeModel(DAILY_ANSWER, delay=0.5)
    app.dependency_overrides[routes.get_dss_writer] = lambda: DssWriter(slow, model_name="fake-gemini", timeout_seconds=0.05)
    body = await daily(client, people, project_id)
    assert (body["status"], body["error"]) == ("failed", "The service was too slow. Try again.")


# --- The memoranda's own model (GEMINI_DSS_MODEL, GEMINI_DSS_THINKING_BUDGET) -------------------------


def test_the_memoranda_model_defaults_to_the_chat_model() -> None:
    unset = Settings(GEMINI_CHAT_MODEL="chat-model", GEMINI_DSS_MODEL="", GEMINI_DSS_THINKING_BUDGET="")
    assert (unset.dss_model, unset.gemini_dss_thinking_budget) == ("chat-model", None)  # empty: the model's default thinking
    assert Settings(GEMINI_CHAT_MODEL="chat-model", GEMINI_DSS_MODEL="  ").dss_model == "chat-model"
    chosen = Settings(GEMINI_CHAT_MODEL="chat-model", GEMINI_DSS_MODEL="dss-model", GEMINI_DSS_THINKING_BUDGET="0")
    assert (chosen.dss_model, chosen.gemini_dss_thinking_budget, chosen.gemini_chat_model) == ("dss-model", 0, "chat-model")
    with pytest.raises(ValueError):
        Settings(GEMINI_DSS_THINKING_BUDGET="-2")


@pytest.mark.parametrize(("env", "model_name", "budget"), [
    ({"GEMINI_CHAT_MODEL": "chat-model"}, "chat-model", None),
    ({"GEMINI_CHAT_MODEL": "chat-model", "GEMINI_DSS_MODEL": "dss-model", "GEMINI_DSS_THINKING_BUDGET": "0"}, "dss-model", 0),
], ids=["unset", "set"])
def test_the_memoranda_writer_uses_its_own_model_and_thinking(monkeypatch, env, model_name, budget) -> None:
    settings = Settings(**{"GEMINI_DSS_MODEL": "", "GEMINI_DSS_THINKING_BUDGET": "", **env})
    monkeypatch.setattr(routes, "get_settings", lambda: settings)
    routes.get_dss_writer.cache_clear()
    try:
        writer = routes.get_dss_writer()
    finally:
        routes.get_dss_writer.cache_clear()
    assert (writer.model_name, writer.thinking_budget) == (model_name, budget)  # model_name is stored on each document
    assert writer.llm.model.endswith(model_name)
    # The logbook matching keeps the chat model.
    assert settings.gemini_chat_model == "chat-model"


async def test_the_thinking_budget_is_sent_with_the_memoranda_call_only_when_set() -> None:
    fake = FakeModel(DAILY_ANSWER)
    await DssWriter(fake, model_name="fake-gemini", thinking_budget=0).write(LlmDailyMemorandum, "system", "prompt", label="test")
    assert fake.options == [{"generation_config": {"thinking_config": {"thinking_budget": 0}}}]
    fake = FakeModel(DAILY_ANSWER)
    await DssWriter(fake, model_name="fake-gemini").write(LlmDailyMemorandum, "system", "prompt", label="test")
    assert fake.options == [{}]  # the model's default


async def test_the_memoranda_model_sends_the_thinking_budget_in_one_attempt() -> None:
    """The real LangChain model (no network): one request, with the thinking budget in it."""
    llm = single_attempt_chat_model(model="gemini-test", api_key="fake-key", timeout_seconds=115)
    fake = FakeGeminiClient(DeadlineExceeded("Deadline expired before operation could complete."))
    llm.client._client = fake
    with pytest.raises(DssGenerationError) as raised:
        await DssWriter(llm, model_name="gemini-test", thinking_budget=0).write(LlmDailyMemorandum, "system", "prompt", label="test")
    assert len(fake.requests) == 1 and fake.options[0]["retry"] is None
    thinking = fake.requests[0].generation_config.thinking_config
    assert "thinking_budget" in thinking and thinking.thinking_budget == 0
    assert raised.value.message == "The service was too slow. Try again."


# --- The answer schema is the one function the model must call -------------------------------------


async def test_the_answer_schema_is_forced_for_any_model_name() -> None:
    fake = FakeModel(DAILY_ANSWER)
    result = await DssWriter(fake, model_name="gemini-3.5-flash").write(LlmDailyMemorandum, "system", "prompt", label="test")
    assert result == DAILY_ANSWER and fake.tool_choices == ["LlmDailyMemorandum"]


async def test_the_request_forces_the_schema_call_and_its_answer_is_read() -> None:
    args = {"recommendations": [{"text": "Consider reviewing A1.", "basis": ["P0"]}], "limitations": ["No crew data."]}
    llm, client = real_model_replying(gemini_reply(call={"name": "LlmDailyMemorandum", "args": args}))
    result = await DssWriter(llm, model_name="gemini-3.5-flash", thinking_budget=0).write(LlmDailyMemorandum, "system", "prompt", label="test")
    assert result == LlmDailyMemorandum.model_validate(args)
    (request,) = client.requests
    config = request.tool_config.function_calling_config
    assert (config.mode.name, list(config.allowed_function_names)) == ("ANY", ["LlmDailyMemorandum"])  # forced, also for gemini-3.x
    assert [declaration.name for declaration in request.tools[0].function_declarations] == ["LlmDailyMemorandum"]


async def test_the_catch_up_request_caps_the_answer_length() -> None:
    """The real request carries both the thinking budget and the output cap."""
    args = {"measures": [{"activity_code": "B2", "measures": "Consider adding a crew.", "basis": ["C1"]}], "limitations": []}
    llm, client = real_model_replying(gemini_reply(call={"name": "LlmCatchUpPlan", "args": args}))
    writer = DssWriter(llm, model_name="gemini-3.5-flash", thinking_budget=0)
    await writer.write(LlmCatchUpPlan, "system", "prompt", label="test", max_output_tokens=CATCH_UP_MAX_OUTPUT_TOKENS)
    (request,) = client.requests
    assert (request.generation_config.max_output_tokens, request.generation_config.thinking_config.thinking_budget) == (1024, 0)


async def test_a_reply_without_the_schema_call_is_logged_and_refused(caplog) -> None:
    caplog.set_level(logging.INFO, logger="rag_backend.services.dss_documents")
    text = "Here is the memorandum. " * 20  # 480 characters of plain text
    llm, _ = real_model_replying(gemini_reply(text=text, finish="MAX_TOKENS"))
    with pytest.raises(DssGenerationError) as raised:
        await DssWriter(llm, model_name="gemini-3.5-flash").write(LlmDailyMemorandum, "system", "prompt", label="daily_memorandum X")
    assert raised.value.message == CANNOT_CREATE
    (record,) = [r for r in caplog.records if "no answer in the schema" in r.getMessage()]
    assert record.levelname == "WARNING"
    assert record.getMessage() == (
        "Gemini daily_memorandum X: no answer in the schema LlmDailyMemorandum: finish reason MAX_TOKENS, 0 tool calls, "
        f"reply 480 characters: {text[:300]!r}"
    )


async def test_a_schema_call_with_wrong_values_is_logged_and_refused(caplog) -> None:
    caplog.set_level(logging.INFO, logger="rag_backend.services.dss_documents")
    llm, _ = real_model_replying(gemini_reply(call={"name": "LlmDailyMemorandum", "args": {"recommendations": "not a list"}}))
    with pytest.raises(DssGenerationError) as raised:
        await DssWriter(llm, model_name="gemini-3.5-flash").write(LlmDailyMemorandum, "system", "prompt", label="test")
    assert raised.value.message == CANNOT_CREATE
    (record,) = [r for r in caplog.records if "no answer in the schema" in r.getMessage()]
    assert "finish reason STOP, 1 tool calls, reply 0 characters: ''" in record.getMessage()


async def test_a_plain_text_reply_fails_the_whole_letter(client, people, project_id, model, embedder, store, writer) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    writer.answer = AIMessage(content="I cannot use the function.", response_metadata={"finish_reason": "STOP"})
    body = await daily(client, people, project_id)
    assert (body["status"], body["error"], body["body"]) == ("failed", CANNOT_CREATE, None)
    assert len(writer.calls) == 1  # no automatic re-ask


# --- Try again (a failed letter only) ---------------------------------------------------------------


async def test_a_stopped_generation_counts_as_failed_and_can_be_tried_again(client, people, project_id, model, embedder, store, writer, session_factory) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    body = await daily(client, people, project_id)
    url = f"{memoranda_url(project_id)}/{body['id']}"
    ana = people["headers"]["ana"]
    async with session_factory() as session:
        long_ago = datetime.now(timezone.utc) - timedelta(minutes=10)
        await session.execute(update(DssDocument).where(DssDocument.id == uuid.UUID(body["id"])).values(status="generating", started_at=long_ago))
        await session.commit()
    stopped = (await client.get(url, headers=ana)).json()
    assert (stopped["status"], stopped["error"]) == ("failed", GENERATION_STOPPED)
    again = await client.post(f"{url}/regenerate", headers=ana)
    assert again.status_code == 202, again.text
    assert (await client.get(url, headers=ana)).json()["status"] == "draft"


async def test_a_running_generation_is_not_started_twice(client, people, project_id, model, embedder, store, writer, session_factory) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    body = await daily(client, people, project_id)
    async with session_factory() as session:
        await session.execute(
            update(DssDocument).where(DssDocument.id == uuid.UUID(body["id"])).values(status="generating", started_at=datetime.now(timezone.utc))
        )
        await session.commit()
    url = f"{memoranda_url(project_id)}/{body['id']}"
    again = await client.post(f"{url}/regenerate", headers=people["headers"]["ana"])
    assert (again.status_code, again.json()["detail"]) == (409, "The document is being generated. Wait for it to finish.")
    assert (await client.delete(url, headers=people["headers"]["ana"])).status_code == 409


async def test_try_again_keeps_the_type_date_notes_and_recipient(client, people, project_id, model, embedder, store, writer, session_factory) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    writer.answer = RuntimeError("ServiceUnavailable: 503 This model is currently experiencing high demand.")
    notes = "Wet formworks near F-3."
    failed = await daily(client, people, project_id, memo_type="safety", notes=notes, recipient_id=people["ids"]["pedro"])
    assert failed["status"] == "failed" and failed["can_edit"] is True
    url = f"{memoranda_url(project_id)}/{failed['id']}"
    writer.answer = answer("Consider a toolbox talk on the wet formworks.", "N1")
    assert (await client.post(f"{url}/regenerate", headers=people["headers"]["ana"])).status_code == 202
    again = (await client.get(url, headers=people["headers"]["ana"])).json()
    assert again["status"] == "draft", again["error"]
    assert (again["memo_type"], again["memo_date"], again["notes"], again["recipient_username"]) == ("safety", "2026-01-10", notes, "pedro")
    assert "Manager notes: Wet formworks near F-3." in again["body"] and len(writer.calls) == 2
    # A draft is edited or discarded, not generated again (decision (c)).
    refused = await client.post(f"{url}/regenerate", headers=people["headers"]["ana"])
    assert (refused.status_code, refused.json()["detail"]) == (409, "A draft is edited or discarded, not generated again.")


# --- Preview, edit, send, discard --------------------------------------------------------------------------


async def test_the_manager_previews_edits_and_sends_the_letter(client, people, project_id, model, embedder, store, writer, session_factory) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    writer.answer = answer("Consider reviewing the excavation for footings with the site engineer.", "M1")
    body = await daily(client, people, project_id)
    url = f"{memoranda_url(project_id)}/{body['id']}"
    ana, pedro = people["headers"]["ana"], people["headers"]["pedro"]

    edited_text = body["body"].replace("Consider reviewing the excavation", "Please review the excavation")
    edited = await client.patch(url, headers=ana, json={"body": edited_text, "subject": "Daily Site Report for 10 January 2026 (A1)"})
    assert edited.status_code == 200, edited.text
    assert edited.json()["body"] == edited_text and edited.json()["updated_by"] == "ana"
    assert edited.json()["letter"].startswith(f"{edited.json()['header']}\n\n{edited_text}\n\nRespectfully yours,")  # the preview follows the edits

    sent = await client.post(f"{url}/send", headers=ana, json={})
    assert sent.status_code == 200, sent.text
    document = sent.json()
    assert document["status"] == "sent" and document["sent_by"] == "ana" and document["sent_at"] and document["letter_id"]
    assert document["can_edit"] is False and "Please review the excavation for footings with the site engineer." in flat(document["letter"])
    assert document["read_at"] is None
    assert_nothing_hidden_is_shown(document)

    # The contractor's notification: the letter of the memorandum's category, header and text.
    notifications = (await client.get("/api/v1/notifications", headers=pedro)).json()
    (item,) = [n for n in notifications["notifications"] if n["kind"] == "letter"]
    assert item["letter"]["category"] == "daily_memorandum" and item["letter"]["subject"] == "Daily Site Report for 10 January 2026 (A1)"
    assert item["letter"]["body"] == document["letter"] and item["letter"]["body"].lstrip().startswith("Republic of the Philippines\n")
    assert item["letter"]["body"].endswith("Respectfully yours,\n\n\nEngineering and Construction Office\neco@example.edu.ph")
    assert item["letter"]["sender"] == "Engineering and Construction Office"  # the office; the manager only in the database
    assert not FACT_ID.search(item["letter"]["body"]) and item["read"] is False
    async with session_factory() as session:  # the cited copy and the facts stay, for audit
        kept = await session.get(DssDocument, uuid.UUID(body["id"]))
        letter = await session.get(ProjectLetter, uuid.UUID(document["letter_id"]))
        assert kept is not None and letter is not None
        assert kept.body == edited_text and "[M1]" in kept.cited_body and kept.facts
        assert letter.body == document["letter"] and (letter.sender_username, kept.sent_by) == ("ana", "ana")

    # A sent letter is read-only history, with the contractor's read status.
    assert (await client.patch(url, headers=ana, json={"body": "changed"})).status_code == 409
    assert (await client.post(f"{url}/send", headers=ana, json={})).status_code == 409
    assert (await client.post(f"{url}/regenerate", headers=ana)).status_code == 409
    history = (await client.get(memoranda_url(project_id), headers=ana)).json()
    assert [(d["id"], d["status"], d["memo_type"], d["recipient_username"], d["read_at"]) for d in history] == [
        (body["id"], "sent", "site_report", "pedro", None)
    ]
    assert (await client.post(f"/api/v1/notifications/{item['id']}/read", headers=pedro)).status_code == 200
    (sent_item,) = (await client.get(memoranda_url(project_id), headers=ana)).json()
    assert sent_item["read_at"] is not None and sent_item["letter"] == document["letter"]

    # Deleting the project removes its memoranda with its letters.
    deleted = await client.delete(f"/api/v1/projects/{project_id}", headers=ana)
    assert deleted.status_code == 200 and deleted.json()["counts"]["memoranda"] == 1
    async with session_factory() as session:
        assert (await session.execute(select(DssDocument))).scalars().all() == []
        assert (await session.execute(select(ProjectLetter))).scalars().all() == []
        assert (await session.execute(select(ContractorNotification).where(ContractorNotification.letter_id.isnot(None)))).scalars().all() == []


async def test_a_typed_fact_id_never_reaches_the_contractor(client, people, project_id, model, embedder, store, writer) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    writer.answer = answer("Consider confirming the 27 workers recorded.", "W0")
    body = await daily(client, people, project_id, memo_type="manpower")
    assert body["status"] == "draft", body["error"]
    url = f"{memoranda_url(project_id)}/{body['id']}"
    await client.patch(url, headers=people["headers"]["ana"], json={"body": body["body"] + "\n   Please confirm. [W1]"})
    sent = (await client.post(f"{url}/send", headers=people["headers"]["ana"], json={})).json()
    assert "Please confirm.\n\nRespectfully yours," in sent["letter"] and not FACT_ID.search(sent["letter"])


async def test_it_is_sent_only_to_an_active_contractor_member(client, people, project_id, model, embedder, store, writer, session_factory) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    async with session_factory() as session:
        carlos = await UserRepository(session).create_user("carlos", hash_password("contractor-two-pw"), role="contractor")
    body = await daily(client, people, project_id)
    url = f"{memoranda_url(project_id)}/{body['id']}"
    ana = people["headers"]["ana"]
    for recipient in (people["ids"]["juan"], str(carlos.id), str(uuid.uuid4())):  # a site engineer, a non-member, nobody
        response = await client.post(f"{url}/send", headers=ana, json={"recipient_id": recipient})
        assert response.status_code == 422 and "active contractor who is a member" in response.json()["detail"]
    assert (await client.patch(url, headers=ana, json={"recipient_id": str(carlos.id)})).status_code == 422
    cleared = await client.patch(url, headers=ana, json={"recipient_id": None})
    assert cleared.json()["recipient_username"] is None and "(choose a contractor before sending)" in cleared.json()["header"]
    missing = await client.post(f"{url}/send", headers=ana, json={})
    assert (missing.status_code, missing.json()["detail"]) == (422, "Choose the contractor to send it to.")
    chosen = await client.post(f"{url}/send", headers=ana, json={"recipient_id": people["ids"]["pedro"]})
    assert chosen.status_code == 200 and chosen.json()["recipient_username"] == "pedro"


async def test_discard_deletes_a_draft(client, people, project_id, model, embedder, store, writer) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    body = await daily(client, people, project_id, memo_type="weather")
    url = f"{memoranda_url(project_id)}/{body['id']}"
    ana = people["headers"]["ana"]
    discarded = await client.delete(url, headers=ana)
    assert (discarded.status_code, discarded.json()) == (200, {"deleted": body["id"]})
    assert (await client.get(url, headers=ana)).status_code == 404
    assert (await client.get(memoranda_url(project_id), headers=ana)).json() == []


async def test_deleting_a_sent_memorandum_removes_its_letter_and_notification(client, people, project_id, model, embedder, store, writer, session_factory) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    body = await daily(client, people, project_id)
    url = f"{memoranda_url(project_id)}/{body['id']}"
    headers = people["headers"]
    ana, pedro = headers["ana"], headers["pedro"]
    letter_id = (await client.post(f"{url}/send", headers=ana, json={})).json()["letter_id"]
    assert [n["kind"] for n in (await client.get("/api/v1/notifications", headers=pedro)).json()["notifications"]].count("letter") == 1
    for refused in ("juan", "pedro", "maria"):  # site engineer, contractor, admin
        assert (await client.delete(url, headers=headers[refused])).status_code == 403, refused
    deleted = await client.delete(url, headers=ana)
    assert (deleted.status_code, deleted.json()) == (200, {"deleted": body["id"]})
    # Gone everywhere: the manager's list, the project's letters and the contractor's notifications.
    assert (await client.get(memoranda_url(project_id), headers=ana)).json() == []
    assert (await client.get(f"/api/v1/projects/{project_id}/letters", headers=ana)).json() == []
    assert [n for n in (await client.get("/api/v1/notifications", headers=pedro)).json()["notifications"] if n["kind"] == "letter"] == []
    async with session_factory() as session:
        assert await session.get(DssDocument, uuid.UUID(body["id"])) is None
        assert await session.get(ProjectLetter, uuid.UUID(letter_id)) is None
        assert (await session.execute(select(ContractorNotification).where(ContractorNotification.letter_id.isnot(None)))).scalars().all() == []
    recorded = await audit_log(session_factory, "memorandum_sent", "memorandum_deleted")
    assert [(action, actor, target) for action, actor, target, _ in recorded] == [("memorandum_sent", "ana", body["id"]), ("memorandum_deleted", "ana", body["id"])]
    assert recorded[0][3]["recipient"] == "pedro" and recorded[1][3]["status"] == "sent"


# --- Roles: only the manager ----------------------------------------------------------------------------


async def test_only_the_manager_sees_the_memoranda(client, people, project_id, model, embedder, store, writer) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    body = await daily(client, people, project_id)
    url = f"{memoranda_url(project_id)}/{body['id']}"
    headers = people["headers"]
    every_call = (
        ("GET", memoranda_url(project_id), {}),
        ("GET", url, {}),
        ("POST", memoranda_url(project_id), {"json": {"kind": "catch_up_plan"}}),
        ("PATCH", url, {"json": {"body": "x"}}),
        ("POST", f"{url}/regenerate", {}),
        ("POST", f"{url}/send", {"json": {}}),
        ("DELETE", url, {}),
    )
    # A site engineer (also a member), the contractor (who reads the letters sent to him in his
    # notifications), the admin and a pending account: all refused, before any query.
    for username in ("juan", "rosa", "pedro", "maria", "nobody"):
        for method, path, kwargs in every_call:
            assert (await client.request(method, path, headers=headers[username], **kwargs)).status_code == 403, (username, method, path)
    assert (await client.get(memoranda_url(project_id))).status_code == 401
    assert len((await client.get(memoranda_url(project_id), headers=headers["ana"])).json()) == 1


async def test_the_recommendations_endpoint_is_gone(client, people, project_id) -> None:  # noqa: F811
    response = await client.post(f"/api/v1/projects/{project_id}/recommendations", headers=people["headers"]["ana"])
    assert response.status_code in (404, 405)
    assert not hasattr(routes, "get_recommendation_engine")


async def test_an_unknown_document_is_404(client, people, project_id, writer) -> None:  # noqa: F811
    response = await client.get(f"{memoranda_url(project_id)}/{uuid.uuid4()}", headers=people["headers"]["ana"])
    assert (response.status_code, response.json()["detail"]) == (404, "Document not found.")


async def test_a_contractor_login_still_works_for_notifications(client, people, session_factory) -> None:  # noqa: F811
    # The letter categories grew; a contractor without letters still gets an empty list.
    async with session_factory() as session:
        await UserRepository(session).create_user("dina", hash_password("contractor-three-pw"), role="contractor")
    dina = await login(client, "dina", "contractor-three-pw")
    assert (await client.get("/api/v1/notifications", headers=dina)).json() == {"unread_count": 0, "notifications": []}


# --- The next model writes the letter when one is busy or out of quota -----------------------------


@pytest.fixture(autouse=False)
def fresh_rest():
    from rag_backend.services import llm_service

    llm_service._resting_until.clear()
    yield
    llm_service._resting_until.clear()


async def test_the_next_model_writes_the_letter_when_today_s_quota_is_used_up(fresh_rest) -> None:
    from google.api_core.exceptions import ResourceExhausted, ServiceUnavailable
    out_of_quota = FakeModel(ResourceExhausted("429 You exceeded your current quota"))
    overloaded = FakeModel(ServiceUnavailable("503 high demand"))
    working = FakeModel(DAILY_ANSWER)
    writer = DssWriter(out_of_quota, model_name="gemini-flash-latest", fallbacks=[("gemini-3.5-flash", overloaded), ("gemini-flash-lite-latest", working)])
    assert await writer.write(LlmDailyMemorandum, "system", "prompt", label="test") == DAILY_ANSWER
    assert writer.used_model == "gemini-flash-lite-latest"  # stored with the letter
    assert (len(out_of_quota.calls), len(overloaded.calls), len(working.calls)) == (1, 1, 1)
    # The next letter starts with the model that answered (the busy ones rest).
    await writer.write(LlmDailyMemorandum, "system", "prompt", label="test")
    assert (len(out_of_quota.calls), len(overloaded.calls), len(working.calls)) == (1, 1, 2)


async def test_the_usage_limit_message_shows_only_when_every_model_is_out_of_quota(fresh_rest) -> None:
    from google.api_core.exceptions import ResourceExhausted
    models = [FakeModel(ResourceExhausted("429 quota")) for _ in range(3)]
    writer = DssWriter(models[0], model_name="m0", fallbacks=[("m1", models[1]), ("m2", models[2])])
    with pytest.raises(DssGenerationError) as raised:
        await writer.write(LlmDailyMemorandum, "system", "prompt", label="test")
    assert raised.value.message == "Today's usage limit has been reached. Try again tomorrow."
    assert [len(item.calls) for item in models] == [1, 1, 1]


async def test_an_answer_that_is_not_the_schema_does_not_switch_models(fresh_rest) -> None:
    broken, spare = FakeModel("not a memorandum"), FakeModel(DAILY_ANSWER)
    with pytest.raises(DssGenerationError):
        await DssWriter(broken, model_name="m0", fallbacks=[("m1", spare)]).write(LlmDailyMemorandum, "system", "prompt", label="test")
    assert spare.calls == []


def test_the_writer_and_the_matcher_get_the_fallback_models(monkeypatch) -> None:
    settings = Settings(GEMINI_DSS_MODEL="", GEMINI_CHAT_MODEL="gemini-flash-latest", GEMINI_FALLBACK_MODELS="gemini-3.5-flash, gemini-flash-latest,gemini-flash-lite-latest")
    monkeypatch.setattr(routes, "get_settings", lambda: settings)
    for factory in (routes.get_dss_writer, routes.get_logbook_matcher):
        if hasattr(factory, "cache_clear"):
            factory.cache_clear()
        try:
            assert [name for name, _ in factory().fallbacks] == ["gemini-3.5-flash", "gemini-flash-lite-latest"]
        finally:
            if hasattr(factory, "cache_clear"):
                factory.cache_clear()
