"""Daily Construction Logbook OCR: upload, extraction checks, review, verification and access.

LlamaParse and Gemini are replaced by fakes, so no test calls a real API. Accounts (from
test_project_members): maria admin, ana manager, juan/rosa site engineers, pedro contractor,
nobody pending.
"""

import math
import re
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select

from rag_backend.api import routes
from rag_backend.database.models import DailyLogbook, DocumentMetadata
from rag_backend.main import app
from rag_backend.services.document_storage import DocumentStorage
from rag_backend.services.errors import EmptyDocumentError
from rag_backend.services.logbook_extraction import (
    ACTIVITY_CATEGORIES,
    CONCERN_LABELS,
    EQUIPMENT_STATUSES,
    EQUIPMENT_TYPES,
    MANPOWER_ROLES,
    REVIEW_THRESHOLD,
    SYSTEM_PROMPT,
    VISITOR_GENDERS,
    WEATHER_CONDITIONS,
    LlmActivity,
    LlmConcern,
    LlmEquipment,
    LlmEquipmentOther,
    LlmLogbook,
    LlmManpower,
    LlmManpowerOther,
    LlmValue,
    LlmVisitor,
    LlmWeatherReading,
    LlmWeatherSlot,
    LogbookInterpreter,
    WEATHER_PROMPT,
    WeatherClockReader,
    validate_extraction,
    values_needing_review,
)
from rag_backend.services.project_context import MISSING_DATA

from test_project_documents import assign
from test_project_members import create_project, people  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
PNG = b"\x89PNG\r\n\x1a\n" + b"scanned logbook sheet" * 20
LOG_DATE = "2026-04-15"
OCR_TEXT = "CL No: 0045\nDate: April 15, 2026\nMANPOWER ON SITE\nLaborer 18\nMason 4\n..."


def v(value: str, confidence: float = 0.95) -> LlmValue:
    return LlmValue(value=value, confidence=confidence)


def sample_answer(**changes) -> LlmLogbook:
    answer = LlmLogbook(
        cl_no=v("0045"),
        date=v("April 15, 2026"),
        weather=[
            LlmWeatherSlot(slot="am-7", condition="fair", confidence=0.9),
            LlmWeatherSlot(slot="pm-1", condition="Rainy Shower", confidence=0.6),
        ],
        manpower=[LlmManpower(role="Laborer", count=v("18")), LlmManpower(role="Mason", count=v("4", 0.55))],
        manpower_others=[LlmManpowerOther(name=v("Steel Man"), count=v("5"))],
        equipment=[LlmEquipment(equipment="Dump Truck", status=v("✓"), units=v("2"))],
        activities=[LlmActivity(category="Civil/ Structural Works", text=v("Pouring of footing F-1 to F-4"))],
        visitors=[LlmVisitor(name=v("Visitor One"), position=v("Inspector"), company=v("ECO"), gender=v("Male"))],
        concerns=[LlmConcern(label="Issues/ Risk:", text=v("Afternoon rain."))],
    )
    return answer.model_copy(update=changes)


class FakeOcr:
    """Stands in for LlamaParse."""

    def __init__(self, text: str = OCR_TEXT, error: Exception | None = None) -> None:
        self.text, self.error, self.calls = text, error, []

    def parse_bytes(self, content: bytes, filename: str) -> str:
        self.calls.append(filename)
        if self.error is not None:
            raise self.error
        return self.text


class FakeModel:
    """Stands in for ChatGoogleGenerativeAI (structured output)."""

    def __init__(self, answer) -> None:
        self.answer, self.calls, self.schemas = answer, [], []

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


@pytest.fixture
def storage(client, tmp_path):
    files = DocumentStorage(tmp_path / "document-files")
    app.dependency_overrides[routes.get_document_storage] = lambda: files
    return files


@pytest.fixture
def ocr(client):
    fake = FakeOcr()
    app.dependency_overrides[routes.get_parser_service] = lambda: fake
    return fake


@pytest.fixture
def model(client):
    fake = FakeModel(sample_answer())
    interpreter = LogbookInterpreter(fake, model_name="fake-gemini")
    app.dependency_overrides[routes.get_logbook_interpreter] = lambda: interpreter
    return fake


def clock(*segments: tuple[str, str, float], found: bool = True) -> LlmWeatherReading:
    return LlmWeatherReading(clock_found=found, segments=[LlmWeatherSlot(slot=s, condition=c, confidence=k) for s, c, k in segments])


@pytest.fixture
def vision(client):
    """Stands in for Gemini vision reading the weather clock from the scan."""
    fake = FakeModel(clock(("am-7", "fair", 0.9), ("pm-1", "Rainy Shower", 0.6)))
    reader = WeatherClockReader(fake)
    app.dependency_overrides[routes.get_weather_clock_reader] = lambda: reader
    return fake


@pytest.fixture
async def project_id(client, people, storage, ocr, model, vision):  # noqa: F811
    """A project with juan (site engineer) and pedro (contractor) as members; rosa is not a member."""
    project = await create_project(client, people["headers"]["maria"], "PRJ-LOG")
    await assign(client, people, project, "juan")
    await assign(client, people, project, "pedro")
    return project


def url(project: str, *parts: str) -> str:
    return "/".join([f"/api/v1/projects/{project}/logbooks", *parts])


async def upload(client, headers, project, *, log_date=LOG_DATE, filename="logbook.png", content=PNG, replace=None):
    data = {"log_date": log_date}
    if replace is not None:
        data["replace_draft"] = "true" if replace else "false"
    return await client.post(url(project), headers=headers, data=data, files={"file": (filename, content)})


async def counts(session_factory) -> tuple[int, int]:
    async with session_factory() as session:
        logbooks = (await session.execute(select(func.count()).select_from(DailyLogbook))).scalar_one()
        documents = (await session.execute(select(func.count()).select_from(DocumentMetadata))).scalar_one()
    return int(logbooks), int(documents)


def stored_files(storage: DocumentStorage) -> list[Path]:
    return [path for path in storage.root.rglob("*") if path.is_file()] if storage.root.exists() else []


def confirmed(data: dict) -> dict:
    """The data with every value confirmed by the reviewer (confidence 1)."""

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            if set(node) == {"value", "confidence"}:
                return {"value": node["value"], "confidence": 1}
            return {key: walk(value) for key, value in node.items()}
        if isinstance(node, list):
            return [walk(item) for item in node]
        return node

    result = walk(data)
    result["weatherConfidence"] = {slot: 1 for slot in data["weatherConfidence"]}
    return result


# --- Upload -------------------------------------------------------------------------------------


async def test_site_engineer_member_uploads_and_values_are_extracted(client, people, project_id, storage, ocr, model, session_factory) -> None:  # noqa: F811
    response = await upload(client, people["headers"]["juan"], project_id)

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "needs_review"
    assert body["log_date"] == LOG_DATE
    assert body["cl_no"] == "0045"
    assert body["uploaded_by"] == "juan"
    assert body["extraction_model"] == "fake-gemini"
    assert body["ocr_text"] == OCR_TEXT
    assert body["review_threshold"] == REVIEW_THRESHOLD
    data = body["data"]
    assert data == body["extracted"]
    assert data["clNo"] == {"value": "0045", "confidence": 0.95}
    assert data["weather"] == {"am-7": "fair", "pm-1": "rainy_shower"}
    assert data["weatherConfidence"] == {"am-7": 0.9, "pm-1": 0.6}
    assert data["manpower"] == {"Laborer": {"value": "18", "confidence": 0.95}, "Mason": {"value": "4", "confidence": 0.55}}
    assert data["manpowerOthers"] == [{"name": {"value": "Steel Man", "confidence": 0.95}, "count": {"value": "5", "confidence": 0.95}}]
    assert data["equipment"] == {"Dump Truck": {"status": {"value": "operational", "confidence": 0.95}, "units": {"value": "2", "confidence": 0.95}}}
    assert data["activities"] == {"Civil/ Structural Works": [{"value": "Pouring of footing F-1 to F-4", "confidence": 0.95}]}
    assert data["visitors"][0]["gender"] == {"value": "Male", "confidence": 0.95}
    assert data["concerns"] == {"Issues/ Risk:": {"value": "Afternoon rain.", "confidence": 0.95}}
    assert body["values_to_review"] == 2  # weather pm-1 and Mason

    # OCR read the uploaded scan; the model received only the OCR text with the form rules.
    assert ocr.calls == ["logbook.png"]
    (messages,) = model.calls
    assert messages[0].content == SYSTEM_PROMPT
    assert OCR_TEXT in messages[1].content
    assert model.schemas == [LlmLogbook]

    # The original scan is stored unchanged with its document row (type daily_logbook).
    async with session_factory() as session:
        document = (await session.execute(select(DocumentMetadata))).scalar_one()
    assert document.document_type == "daily_logbook"
    assert str(document.project_id) == project_id
    assert document.storage_key == f"daily_logbook/{body['file']['file_id']}.png"
    assert (storage.root / document.storage_key).read_bytes() == PNG
    assert body["file"] == {"file_id": str(document.file_id), "filename": "logbook.png", "content_type": "image/png", "size_bytes": len(PNG)}


@pytest.mark.parametrize("username", ["maria", "ana", "pedro", "nobody"])
async def test_only_site_engineers_may_upload(client, people, project_id, storage, ocr, session_factory, username) -> None:  # noqa: F811
    response = await upload(client, people["headers"][username], project_id)
    assert response.status_code == 403
    assert ocr.calls == []
    assert await counts(session_factory) == (0, 0)
    assert stored_files(storage) == []


async def test_site_engineer_who_is_not_a_member_cannot_upload(client, people, project_id, storage, ocr, session_factory) -> None:  # noqa: F811
    response = await upload(client, people["headers"]["rosa"], project_id)
    assert response.status_code == 404
    assert response.json()["detail"] == "Project not found."
    assert ocr.calls == []
    assert await counts(session_factory) == (0, 0)


async def test_upload_requires_sign_in(client, project_id) -> None:
    assert (await upload(client, {}, project_id)).status_code == 401


@pytest.mark.parametrize(
    ("changes", "status"),
    [({"log_date": "15/04/2026"}, 422), ({"log_date": ""}, 422), ({"filename": "logbook.docx"}, 400), ({"content": b"not a png"}, 400)],
    ids=["bad-date", "no-date", "word-file", "content-mismatch"],
)
async def test_upload_input_is_checked_before_ocr(client, people, project_id, storage, ocr, session_factory, changes, status) -> None:  # noqa: F811
    response = await upload(client, people["headers"]["juan"], project_id, **changes)
    assert response.status_code == status, response.text
    assert ocr.calls == []
    assert await counts(session_factory) == (0, 0)
    assert stored_files(storage) == []


# --- Viewing ----------------------------------------------------------------------------------


async def test_members_managers_and_admins_can_view(client, people, project_id, storage) -> None:  # noqa: F811
    logbook = (await upload(client, people["headers"]["juan"], project_id)).json()
    for username in ("juan", "pedro", "ana", "maria"):
        headers = people["headers"][username]
        listed = await client.get(url(project_id), headers=headers)
        assert listed.status_code == 200, (username, listed.text)
        assert [item["id"] for item in listed.json()] == [logbook["id"]]
        assert listed.json()[0]["values_to_review"] == 2
        detail = await client.get(url(project_id, logbook["id"]), headers=headers)
        assert detail.status_code == 200
        assert detail.json()["data"] == logbook["data"]
        scan = await client.get(url(project_id, logbook["id"], "file"), headers=headers)
        assert scan.status_code == 200
        assert scan.content == PNG
        assert scan.headers["content-type"] == "image/png"


async def test_non_members_cannot_view(client, people, project_id, storage) -> None:  # noqa: F811
    logbook = (await upload(client, people["headers"]["juan"], project_id)).json()
    for path in (url(project_id), url(project_id, logbook["id"]), url(project_id, logbook["id"], "file")):
        assert (await client.get(path, headers=people["headers"]["rosa"])).status_code == 404
        assert (await client.get(path, headers=people["headers"]["nobody"])).status_code == 403


async def test_logbook_scans_stay_out_of_the_document_workspace(client, people, project_id, storage) -> None:  # noqa: F811
    logbook = (await upload(client, people["headers"]["juan"], project_id)).json()
    file_id = logbook["file"]["file_id"]
    assert (await client.get("/api/v1/documents", headers=people["headers"]["juan"])).json() == []
    assert (await client.delete(f"/api/v1/documents/{file_id}", headers=people["headers"]["juan"])).status_code == 404
    admin = await client.delete(f"/api/v1/admin/documents/{file_id}", headers=people["headers"]["maria"])
    assert admin.status_code == 409
    assert (await client.get(url(project_id, logbook["id"], "file"), headers=people["headers"]["juan"])).status_code == 200


# --- Duplicate dates ---------------------------------------------------------------------------


async def test_a_second_upload_for_the_same_date_is_refused_without_ocr(client, people, project_id, storage, ocr, session_factory) -> None:  # noqa: F811
    await upload(client, people["headers"]["juan"], project_id)
    response = await upload(client, people["headers"]["juan"], project_id)
    assert response.status_code == 409
    assert "unverified logbook already exists" in response.json()["detail"]
    assert len(ocr.calls) == 1
    assert await counts(session_factory) == (1, 1)
    # Another date is a separate logbook.
    other = await upload(client, people["headers"]["juan"], project_id, log_date="2026-04-16")
    assert other.status_code == 201


async def test_an_unverified_draft_is_replaced_only_on_request(client, people, project_id, storage, model, session_factory) -> None:  # noqa: F811
    first = (await upload(client, people["headers"]["juan"], project_id)).json()
    model.answer = sample_answer(cl_no=v("0046"))
    response = await upload(client, people["headers"]["juan"], project_id, replace=True, content=PNG + b"rescanned")

    assert response.status_code == 201, response.text
    second = response.json()
    assert second["id"] != first["id"] and second["cl_no"] == "0046"
    assert await counts(session_factory) == (1, 1)
    assert [path.read_bytes() for path in stored_files(storage)] == [PNG + b"rescanned"]
    assert (await client.get(url(project_id, first["id"]), headers=people["headers"]["juan"])).status_code == 404


async def test_a_verified_logbook_is_never_replaced(client, people, project_id, storage, ocr, session_factory) -> None:  # noqa: F811
    logbook = (await upload(client, people["headers"]["juan"], project_id)).json()
    verified = await client.post(url(project_id, logbook["id"], "verify"), headers=people["headers"]["juan"], json={"data": confirmed(logbook["data"])})
    assert verified.status_code == 200, verified.text

    response = await upload(client, people["headers"]["juan"], project_id, replace=True)
    assert response.status_code == 409
    assert "verified logbook already exists" in response.json()["detail"]
    assert len(ocr.calls) == 1
    assert await counts(session_factory) == (1, 1)
    assert (await client.get(url(project_id, logbook["id"]), headers=people["headers"]["juan"])).json()["status"] == "verified"


# --- Review and verification --------------------------------------------------------------------


async def test_review_and_verify_flow(client, people, project_id, storage) -> None:  # noqa: F811
    juan = people["headers"]["juan"]
    logbook = (await upload(client, juan, project_id)).json()
    data = logbook["data"]

    # Values below the threshold block verification.
    refused = await client.post(url(project_id, logbook["id"], "verify"), headers=juan, json={"data": data})
    assert refused.status_code == 409
    assert "2 value(s) still need review" in refused.json()["detail"]
    assert "Manpower Mason" in refused.json()["detail"] and "Weather pm-1" in refused.json()["detail"]

    # The site engineer corrects one value (and confirms it) and saves a draft.
    data["manpower"]["Mason"] = {"value": "5", "confidence": 1}
    saved = await client.put(url(project_id, logbook["id"]), headers=juan, json={"data": data})
    assert saved.status_code == 200, saved.text
    assert saved.json()["status"] == "needs_review"
    assert saved.json()["values_to_review"] == 1
    assert saved.json()["reviewed_by"] == "juan"
    assert saved.json()["data"]["manpower"]["Mason"] == {"value": "5", "confidence": 1.0}
    assert saved.json()["extracted"]["manpower"]["Mason"] == {"value": "4", "confidence": 0.55}  # the reading is kept

    # Everything confirmed: verified.
    final = confirmed(saved.json()["data"])
    final["clNo"] = {"value": "0045-A", "confidence": 1}
    verified = await client.post(url(project_id, logbook["id"], "verify"), headers=juan, json={"data": final})
    assert verified.status_code == 200, verified.text
    body = verified.json()
    assert body["status"] == "verified"
    assert body["verified_by"] == "juan" and body["verified_at"]
    assert body["values_to_review"] == 0
    assert body["cl_no"] == "0045-A"

    # A verified logbook is locked.
    assert (await client.put(url(project_id, logbook["id"]), headers=juan, json={"data": final})).status_code == 409
    assert (await client.post(url(project_id, logbook["id"], "verify"), headers=juan, json={"data": final})).status_code == 409
    assert (await client.delete(url(project_id, logbook["id"]), headers=juan)).status_code == 409


@pytest.mark.parametrize("username", ["maria", "ana", "pedro"])
async def test_only_site_engineers_review_verify_and_delete(client, people, project_id, storage, username) -> None:  # noqa: F811
    logbook = (await upload(client, people["headers"]["juan"], project_id)).json()
    headers = people["headers"][username]
    data = {"data": confirmed(logbook["data"])}
    assert (await client.put(url(project_id, logbook["id"]), headers=headers, json=data)).status_code == 403
    assert (await client.post(url(project_id, logbook["id"], "verify"), headers=headers, json=data)).status_code == 403
    assert (await client.delete(url(project_id, logbook["id"]), headers=headers)).status_code == 403
    assert (await client.get(url(project_id, logbook["id"]), headers=headers)).json()["status"] == "needs_review"


async def test_site_engineer_who_is_not_a_member_cannot_verify(client, people, project_id, storage) -> None:  # noqa: F811
    logbook = (await upload(client, people["headers"]["juan"], project_id)).json()
    response = await client.post(url(project_id, logbook["id"], "verify"), headers=people["headers"]["rosa"], json={"data": confirmed(logbook["data"])})
    assert response.status_code == 404


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d["manpower"].update({"Welder": {"value": "2", "confidence": 1}}), "not an official manpower row"),
        (lambda d: d["manpower"].update({"Laborer": {"value": "eighteen", "confidence": 1}}), "whole number"),
        (lambda d: d["equipment"].update({"Crane Truck": {"status": {"value": "idle", "confidence": 1}, "units": {"value": "1", "confidence": 1}}}), "not an official equipment row"),
        (lambda d: d["equipment"]["Dump Truck"].update({"status": {"value": "broken", "confidence": 1}}), "choose operational"),
        (lambda d: d["weather"].update({"am-12": "fair"}), "not an hour slot"),
        (lambda d: d["weather"].update({"am-8": "sunny"}), "choose fair"),
        (lambda d: d["activities"].update({"Landscaping": [{"value": "x", "confidence": 1}]}), "not a Construction Activities block"),
        (lambda d: d["visitors"][0].update({"gender": {"value": "M", "confidence": 1}}), "gender column"),
        (lambda d: d.update({"signature": {"value": "x", "confidence": 1}}), "Unknown logbook fields"),
        (lambda d: d.update({"date": {"value": "April 20, 2026", "confidence": 1}}), "not the log date"),
        (lambda d: d["concerns"].update({"Issues/ Risk:": {"value": "x", "confidence": 2}}), "confidence must be a number from 0 to 1"),
    ],
    ids=["unknown-role", "bad-count", "unknown-equipment", "bad-status", "bad-slot", "bad-condition", "unknown-category", "bad-gender", "unknown-field", "other-date", "bad-confidence"],
)
async def test_reviewed_values_are_checked_strictly(client, people, project_id, storage, change, message) -> None:  # noqa: F811
    juan = people["headers"]["juan"]
    logbook = (await upload(client, juan, project_id)).json()
    data = confirmed(logbook["data"])
    change(data)
    response = await client.put(url(project_id, logbook["id"]), headers=juan, json={"data": data})
    assert response.status_code == 422
    assert message in response.json()["detail"]
    assert (await client.get(url(project_id, logbook["id"]), headers=juan)).json()["data"] == logbook["data"]


async def test_site_engineer_deletes_an_unverified_draft(client, people, project_id, storage, session_factory) -> None:  # noqa: F811
    logbook = (await upload(client, people["headers"]["juan"], project_id)).json()
    response = await client.delete(url(project_id, logbook["id"]), headers=people["headers"]["juan"])
    assert response.status_code == 200
    assert response.json() == {"deleted": logbook["id"]}
    assert await counts(session_factory) == (0, 0)
    assert stored_files(storage) == []


# --- Failures leave nothing behind ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("ocr_error", "model_answer", "status", "message"),
    [
        (RuntimeError("LlamaParse quota exceeded"), None, 503, "OCR service is unavailable"),
        (EmptyDocumentError("no text"), None, 422, "No text could be read"),
        (None, RuntimeError("Gemini 429"), 503, "AI extraction service is unavailable"),
        (None, "not a logbook", 503, "AI extraction service is unavailable"),
    ],
    ids=["ocr-down", "ocr-empty", "llm-down", "llm-bad-answer"],
)
async def test_nothing_is_saved_when_ocr_or_the_model_fails(client, people, project_id, storage, ocr, model, session_factory, ocr_error, model_answer, status, message) -> None:  # noqa: F811
    ocr.error = ocr_error
    if model_answer is not None:
        model.answer = model_answer
    response = await upload(client, people["headers"]["juan"], project_id)
    assert response.status_code == status, response.text
    assert message in response.json()["detail"]
    assert "Gemini" not in response.text and "LlamaParse" not in response.text  # no internal error text
    assert await counts(session_factory) == (0, 0)
    assert stored_files(storage) == []


async def test_a_failed_replacement_keeps_the_existing_draft(client, people, project_id, storage, model, session_factory) -> None:  # noqa: F811
    first = (await upload(client, people["headers"]["juan"], project_id)).json()
    model.answer = RuntimeError("Gemini unavailable")
    response = await upload(client, people["headers"]["juan"], project_id, replace=True)
    assert response.status_code == 503
    assert await counts(session_factory) == (1, 1)
    assert (await client.get(url(project_id, first["id"]), headers=people["headers"]["juan"])).status_code == 200
    assert len(stored_files(storage)) == 1


# --- Extraction checks (no API) ---------------------------------------------------------------------


def test_unknown_fields_are_dropped_with_a_note() -> None:
    answer = sample_answer(
        weather=[
            LlmWeatherSlot(slot="am-12", condition="fair", confidence=0.9),
            LlmWeatherSlot(slot="noon", condition="fair", confidence=0.9),
            LlmWeatherSlot(slot="am-8", condition="sunny", confidence=0.9),
            LlmWeatherSlot(slot="AM-09", condition="Heavy Rain", confidence=0.9),
        ],
        manpower=[LlmManpower(role="Welder", count=v("2")), LlmManpower(role="laborer", count=v("12"))],
        equipment=[LlmEquipment(equipment="Crane Truck", status=v("✓"), units=v("1"))],
        activities=[LlmActivity(category="Landscaping", text=v("Planting")), LlmActivity(category="electrical works", text=v("Conduits"))],
        concerns=[LlmConcern(label="Safety:", text=v("Helmets"))],
    )
    data, issues = validate_extraction(answer, log_date=date(2026, 4, 15))
    assert data["weather"] == {"am-9": "heavy_rain"}
    assert data["manpower"] == {"Laborer": {"value": "12", "confidence": 0.95}}
    assert data["equipment"] == {}
    assert data["activities"] == {"Electrical Works": [{"value": "Conduits", "confidence": 0.95}]}
    assert data["concerns"] == {}
    for text in ("'am-12' is not an hour slot", "'noon' is not an hour slot", "'sunny' is not a legend condition", "'Welder' is not an official manpower row",
                 "'Crane Truck' is not an official equipment row", "'Landscaping' is not a Construction Activities block", "'Safety:' is not a form label"):
        assert any(text in issue for issue in issues), text


def test_bad_numbers_are_kept_as_read_but_flagged() -> None:
    answer = sample_answer(
        manpower=[LlmManpower(role="Laborer", count=v("18 pax")), LlmManpower(role="Mason", count=v("five")), LlmManpower(role="Carpenter", count=v("-2"))],
        equipment=[LlmEquipment(equipment="Backhoe", status=v(""), units=v("1.5")), LlmEquipment(equipment="Dump Truck", status=v("broken"), units=v("2"))],
        manpower_others=[LlmManpowerOther(name=v(""), count=v("3"))],
    )
    data, issues = validate_extraction(answer, log_date=date(2026, 4, 15))
    assert data["manpower"]["Laborer"] == {"value": "18 pax", "confidence": 0.3}
    assert data["manpower"]["Mason"] == {"value": "five", "confidence": 0.3}
    assert data["manpower"]["Carpenter"] == {"value": "-2", "confidence": 0.3}
    assert data["equipment"]["Backhoe"] == {"status": {"value": "idle", "confidence": 0.95}, "units": {"value": "1.5", "confidence": 0.3}}
    assert data["equipment"]["Dump Truck"]["status"] == {"value": "idle", "confidence": 0.0}  # unknown mark: blank, for review
    assert data["manpowerOthers"] == [{"name": {"value": "", "confidence": 0.0}, "count": {"value": "3", "confidence": 0.95}}]
    assert sum("is not a whole number" in issue for issue in issues) == 4
    assert any("status 'broken' is not on the legend" in issue for issue in issues)
    assert {"Manpower Laborer", "Manpower Mason", "Equipment Dump Truck (status)", "Manpower others row 1 (role)"} <= set(values_needing_review(data))


def test_missing_values_stay_empty() -> None:
    data, issues = validate_extraction(LlmLogbook(), log_date=date(2026, 4, 15))
    assert data == {
        "clNo": {"value": "", "confidence": 0.0}, "date": {"value": "", "confidence": 0.0}, "weather": {}, "weatherConfidence": {},
        "manpower": {}, "manpowerOthers": [], "equipment": {}, "equipmentOthers": [], "activities": {}, "visitors": [], "concerns": {},
    }
    assert issues == []
    assert values_needing_review(data) == ["CL No.", "Date"]  # the reviewer confirms even blank header fields
    # Blank values the model returned are dropped too, never filled in.
    answer = sample_answer(manpower=[LlmManpower(role="Laborer", count=v(""))], activities=[LlmActivity(category="Electrical Works", text=v("  "))],
                           equipment=[LlmEquipment(equipment="Backhoe", status=v(""), units=v(""))], visitors=[LlmVisitor(name=v(""), position=v(""), company=v(""), gender=v(""))])
    data, _ = validate_extraction(answer, log_date=date(2026, 4, 15))
    assert data["manpower"] == {} and data["activities"] == {} and data["equipment"] == {} and data["visitors"] == []


def test_dates_and_confidences_are_checked() -> None:
    log_date = date(2026, 4, 15)
    for written in ("April 15, 2026", "04/15/2026", "2026-04-15", "Apr 15,2026"):
        data, issues = validate_extraction(sample_answer(date=v(written)), log_date=log_date)
        assert data["date"] == {"value": written, "confidence": 0.95}, written
        assert issues == [], written
    data, issues = validate_extraction(sample_answer(date=v("April 16, 2026")), log_date=log_date)
    assert data["date"] == {"value": "April 16, 2026", "confidence": 0.3}
    assert "differs from the log date entered (2026-04-15)" in issues[0]
    data, issues = validate_extraction(sample_answer(date=v("Apil 1S 2O26")), log_date=log_date)
    assert data["date"] == {"value": "Apil 1S 2O26", "confidence": 0.3}  # kept as read, never corrected
    assert "could not be read as a date" in issues[0]

    data, _ = validate_extraction(sample_answer(cl_no=v("0045", 1.7), manpower=[LlmManpower(role="Laborer", count=v("3", math.nan))]), log_date=log_date)
    assert data["clNo"]["confidence"] == 1.0
    assert data["manpower"]["Laborer"]["confidence"] == 0.0


def test_rows_beyond_the_printed_form_are_dropped() -> None:
    answer = sample_answer(
        activities=[LlmActivity(category="Accessibility Features", text=v(f"Ramp {n}")) for n in range(7)],
        manpower_others=[LlmManpowerOther(name=v(f"Role {n}"), count=v("1")) for n in range(3)],
        equipment_others=[LlmEquipmentOther(name=v(f"Tool {n}"), status=v("x"), units=v("1")) for n in range(5)],
    )
    data, issues = validate_extraction(answer, log_date=date(2026, 4, 15))
    assert len(data["activities"]["Accessibility Features"]) == 5
    assert len(data["manpowerOthers"]) == 2
    assert len(data["equipmentOthers"]) == 4
    assert data["equipmentOthers"][0]["status"] == {"value": "breakdown", "confidence": 0.95}
    assert sum("dropped" in issue for issue in issues) == 2 + 1 + 1


def test_field_lists_match_the_official_form_definitions() -> None:
    source = (ROOT / "src/lib/forms/definitions.ts").read_text(encoding="utf-8")

    def group(pattern: str, text: str = source) -> str:
        match = re.search(pattern, text, re.S)
        assert match, f"pattern not found: {pattern}"
        return match.group(1)

    def ts_list(name: str) -> list[str]:
        return re.findall(r'"([^"]+)"', group(rf"export const {name}[^=]*= \[(.*?)\];"))

    assert list(MANPOWER_ROLES) == ts_list("MANPOWER_LEFT") + ts_list("MANPOWER_RIGHT")
    assert list(EQUIPMENT_TYPES) == ts_list("EQUIPMENT_LEFT") + ts_list("EQUIPMENT_RIGHT")
    assert list(VISITOR_GENDERS) == ts_list("VISITOR_GENDERS")
    assert list(ACTIVITY_CATEGORIES) == ts_list("ACTIVITY_CATEGORY_PAIRS")
    assert list(WEATHER_CONDITIONS) == re.findall(r'key: "([a-z_]+)", legend', source)
    assert list(EQUIPMENT_STATUSES) == re.findall(r'(\w+): "[^"]*"', group(r"EQUIPMENT_STATUS_MARK = \{(.*?)\}"))
    assert list(CONCERN_LABELS) == re.findall(r'"([^"]+)"', group(r"logbook: \[(.*?)\]"))
    threshold = group(r"REVIEW_THRESHOLD = ([0-9.]+)", (ROOT / "src/lib/forms/extracted.ts").read_text(encoding="utf-8"))
    assert REVIEW_THRESHOLD == float(threshold)


def test_missing_data_says_logbooks_are_stored_but_not_used_by_recommendations() -> None:
    [item] = [item for item in MISSING_DATA if item.key == "daily_logbook"]
    assert "no Daily Log Book OCR" not in item.reason
    assert "not used by the recommendations yet" in item.reason


# --- Weather clock (vision) ---------------------------------------------------------------------------

PDF = b"%PDF-1.4\n% scanned logbook\n%%EOF\n"


async def test_the_weather_clock_is_read_from_the_scan_image(client, people, project_id, storage, vision, model) -> None:  # noqa: F811
    model.answer = sample_answer(weather=[LlmWeatherSlot(slot="am-1", condition="heavy_rain", confidence=0.99)])  # text guesses are ignored
    vision.answer = clock(("am-8", "fair", 0.95), ("pm-0", "green", 0.9), ("pm-3", "blue", 0.85))
    body = (await upload(client, people["headers"]["juan"], project_id)).json()
    assert body["data"]["weather"] == {"am-8": "fair", "pm-0": "cloudy", "pm-3": "rainy_shower"}
    assert body["data"]["weatherConfidence"] == {"am-8": 0.95, "pm-0": 0.9, "pm-3": 0.85}
    assert "weatherUnread" not in body["data"]

    # The model saw the scan itself, with the clock-only question.
    (messages,) = vision.calls
    text, media = messages[0].content
    assert text == {"type": "text", "text": WEATHER_PROMPT}
    assert media == {"type": "media", "mime_type": "image/png", "data": PNG}
    assert vision.schemas == [LlmWeatherReading]


async def test_a_pdf_scan_is_sent_as_a_pdf(client, people, project_id, storage, vision) -> None:  # noqa: F811
    response = await upload(client, people["headers"]["juan"], project_id, filename="logbook.pdf", content=PDF)
    assert response.status_code == 201, response.text
    assert vision.calls[0][0].content[1] == {"type": "media", "mime_type": "application/pdf", "data": PDF}


async def test_unknown_slots_and_colours_from_the_clock_are_dropped(client, people, project_id, storage, vision) -> None:  # noqa: F811
    vision.answer = clock(("am-12", "fair", 0.9), ("pm-2", "purple", 0.9), ("noon", "red", 0.9), ("am-3", "red", 0.88))
    body = (await upload(client, people["headers"]["juan"], project_id)).json()
    assert body["data"]["weather"] == {"am-3": "heavy_rain"}
    issues = " ".join(body["extraction_issues"])
    assert "'am-12' is not an hour slot" in issues and "'purple' is not a legend condition" in issues and "'noon' is not an hour slot" in issues


async def test_uncoloured_clock_stays_empty_without_a_flag(client, people, project_id, storage, vision) -> None:  # noqa: F811
    vision.answer = clock()
    body = (await upload(client, people["headers"]["juan"], project_id)).json()
    assert body["data"]["weather"] == {} and body["data"]["weatherConfidence"] == {}
    assert "weatherUnread" not in body["data"]


@pytest.mark.parametrize(
    "failure", [RuntimeError("Gemini vision 500"), "not a reading", clock(("am-1", "fair", 0.9), found=False)], ids=["error", "bad-answer", "clock-not-found"]
)
async def test_a_failed_clock_reading_keeps_the_logbook_with_weather_flagged(client, people, project_id, storage, vision, session_factory, failure) -> None:  # noqa: F811
    juan = people["headers"]["juan"]
    vision.answer = failure
    response = await upload(client, juan, project_id)

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["data"]["weather"] == {} and body["data"]["weatherUnread"] is True
    assert any(issue.startswith("Weather: the clock") for issue in body["extraction_issues"])
    assert body["data"]["manpower"]["Laborer"] == {"value": "18", "confidence": 0.95}  # the rest is saved
    assert await counts(session_factory) == (1, 1)

    # Verify is refused until the site engineer has dealt with the weather.
    data = confirmed(body["data"])
    refused = await client.post(url(project_id, body["id"], "verify"), headers=juan, json={"data": data})
    assert refused.status_code == 409
    assert "Weather (the clock could not be read automatically)" in refused.json()["detail"]
    data["weatherUnread"] = False
    data["weather"], data["weatherConfidence"] = {"am-7": "cloudy"}, {"am-7": 1}
    verified = await client.post(url(project_id, body["id"], "verify"), headers=juan, json={"data": data})
    assert verified.status_code == 200, verified.text
    assert "weatherUnread" not in verified.json()["data"]


async def test_weather_unread_must_be_a_boolean(client, people, project_id, storage) -> None:  # noqa: F811
    juan = people["headers"]["juan"]
    logbook = (await upload(client, juan, project_id)).json()
    data = {**confirmed(logbook["data"]), "weatherUnread": "no"}
    response = await client.put(url(project_id, logbook["id"]), headers=juan, json={"data": data})
    assert response.status_code == 422


async def test_the_clock_reader_refuses_other_files_and_oversized_scans() -> None:
    from rag_backend.services.logbook_extraction import LogbookExtractionUnavailableError, MAX_VISION_BYTES

    reader = WeatherClockReader(FakeModel(clock()))
    with pytest.raises(LogbookExtractionUnavailableError):
        await reader.read(b"x", "docx")
    with pytest.raises(LogbookExtractionUnavailableError):
        await reader.read(b"x" * (MAX_VISION_BYTES + 1), "png")
    assert (await reader.read(PNG, "PNG")).clock_found is True
