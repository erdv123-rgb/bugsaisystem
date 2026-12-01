import base64
import json
import math
import re
import time
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest
from google.api_core.exceptions import DeadlineExceeded, ResourceExhausted, ServiceUnavailable
from langchain_core.messages import AIMessage
from pydantic import BaseModel
from sqlalchemy import func, select

from conftest import audit_log, gemini_reply, real_model_replying
from rag_backend.api import routes
from rag_backend.database.models import DailyLogbook, DocumentMetadata, StoredFile
from rag_backend.main import app
from rag_backend.services import logbook_extraction
from rag_backend.services.document_storage import DocumentStorage
from rag_backend.services.llm_service import GeminiCallError, GeminiRestError, SchemaAnswerError
from rag_backend.services.logbook_extraction import (
    ACTIVITY_CATEGORIES,
    CONCERN_LABELS,
    EQUIPMENT_STATUSES,
    EQUIPMENT_TYPES,
    MANPOWER_ROLES,
    MAX_SCAN_BYTES,
    REVIEW_THRESHOLD,
    SCAN_INSTRUCTION,
    SYSTEM_PROMPT,
    VISITOR_GENDERS,
    WEATHER_CONDITIONS,
    WEATHER_UNREAD_LABEL,
    LlmActivity,
    LlmConcern,
    LlmEquipment,
    LlmEquipmentOther,
    LlmLogbook,
    LlmManpower,
    LlmManpowerOther,
    LlmText,
    LlmValue,
    LlmVisitor,
    LlmWeatherSlot,
    GeminiRestFallback,
    LogbookExtractionUnavailableError,
    LogbookReader,
    LogbookReaderBusyError,
    build_system_prompt,
    load_glossary,
    validate_extraction,
    values_needing_review,
    without_suggestions,
)
from rag_backend.services.logbook_matching import LlmLineMatches, LogbookLineMatcher
from rag_backend.services.project_context import MISSING_DATA
from rag_backend.services.roles import LOGBOOK_UPLOADER_ROLES, SITE_ENGINEER

from test_project_documents import assign
from test_project_members import create_project, people  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
PNG = b"\x89PNG\r\n\x1a\n" + b"scanned logbook sheet" * 20
PDF = b"%PDF-1.4\n% scanned logbook\n%%EOF\n"
LOG_DATE = "2026-04-15"
TOO_LARGE = b"<a scan just over the model's limit>"  # replaced inside the test


def v(value: str, confidence: float = 0.95) -> LlmValue:
    return LlmValue(value=value, confidence=confidence)


def t(value: str, confidence: float = 0.95, suggestion: str = "") -> LlmText:
    return LlmText(value=value, confidence=confidence, suggestion=suggestion)


def sample_answer(**changes) -> LlmLogbook:
    answer = LlmLogbook(
        cl_no=v("0045"),
        date=v("April 15, 2026"),
        clock_found=True,
        weather=[
            LlmWeatherSlot(slot="am-7", condition="fair", confidence=0.9),
            LlmWeatherSlot(slot="pm-1", condition="Rainy Shower", confidence=0.6),
        ],
        manpower=[LlmManpower(role="Laborer", count=v("18")), LlmManpower(role="Mason", count=v("4", 0.55))],
        manpower_others=[LlmManpowerOther(name=t("Steel Man"), count=v("5"))],
        equipment=[LlmEquipment(equipment="Dump Truck", status=v("✓"), units=v("2"))],
        activities=[LlmActivity(category="Civil/ Structural Works", text=t("Pouring of footing F-1 to F-4"))],
        visitors=[LlmVisitor(name=v("Visitor One"), position=v("Inspector"), company=v("ECO"), gender=v("Male"))],
        concerns=[LlmConcern(label="Issues/ Risk:", text=t("Afternoon rain."))],
    )
    return answer.model_copy(update=changes)


class FakeModel:
    """Stands in for ChatGoogleGenerativeAI, through bind_tools only (every call forces its schema:
    llm_service.call_with_schema). The answer may be a function of the call's messages (a different
    answer per call); it comes back as that function's call, or as is when it is an AIMessage (a
    plain-text reply). options records each call's keyword options (for example
    generation_config); tool_choices records the forced function of each bind."""

    def __init__(self, answer, delay: float = 0.0) -> None:
        self.answer, self.delay, self.calls, self.schemas, self.options = answer, delay, [], [], []
        self.tool_choices: list = []

    def _answer(self, messages, options):
        self.calls.append(messages)
        self.options.append(options)
        if self.delay:
            time.sleep(self.delay)
        answer = self.answer(messages) if callable(self.answer) else self.answer
        if isinstance(answer, Exception):
            raise answer
        return answer

    def bind_tools(self, tools, *, tool_choice=None):
        (schema,) = tools
        self.schemas.append(schema)
        self.tool_choices.append(tool_choice)
        model = self

        class Runnable:
            def invoke(self, messages, **options):
                answer = model._answer(messages, options)
                if isinstance(answer, AIMessage):
                    return answer
                args = answer.model_dump() if isinstance(answer, BaseModel) else answer
                return AIMessage(content="", tool_calls=[{"name": schema.__name__, "args": args, "id": "call-1"}])

        return Runnable()


@pytest.fixture
def storage(client, session_factory, tmp_path):
    files = DocumentStorage(session_factory, legacy_root=tmp_path / "document-files")
    app.dependency_overrides[routes.get_document_storage] = lambda: files
    return files


@pytest.fixture
def model(client):
    """The fake Gemini reading the scans. Its `matching` is the fake Gemini matching the verified
    lines to the PERT-CPM (by default it matches nothing), so no test calls the real model."""
    fake = FakeModel(sample_answer())
    reader = LogbookReader(fake, model_name="fake-gemini")
    app.dependency_overrides[routes.get_logbook_reader] = lambda: reader
    fake.matching = FakeModel(LlmLineMatches())
    matcher = LogbookLineMatcher(fake.matching, model_name="fake-gemini")
    app.dependency_overrides[routes.get_logbook_matcher] = lambda: matcher
    return fake


@pytest.fixture
async def project_id(client, people, storage, model):  # noqa: F811
    """A project with juan (site engineer) and pedro (contractor) as members; rosa is not a member."""
    project = await create_project(client, people["headers"]["ana"], "PRJ-LOG")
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


async def stored_files(storage: DocumentStorage) -> list[bytes]:
    """The contents of the stored files (the stored_files table), oldest first."""
    async with storage.session_factory() as session:
        return list((await session.execute(select(StoredFile.content).order_by(StoredFile.created_at))).scalars())


async def stored_keys(storage: DocumentStorage) -> set[str]:
    """The storage keys of the stored files."""
    async with storage.session_factory() as session:
        return set((await session.execute(select(StoredFile.storage_key))).scalars())


def confirmed(data: dict) -> dict:
    """The data with every value confirmed as read by the reviewer (confidence 1, suggestions declined)."""

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            if {"value", "confidence"} <= set(node) <= {"value", "confidence", "suggestion"}:
                return {"value": node["value"], "confidence": 1}
            return {key: walk(value) for key, value in node.items()}
        if isinstance(node, list):
            return [walk(item) for item in node]
        return node

    result = walk(data)
    result["weatherConfidence"] = {slot: 1 for slot in data["weatherConfidence"]}
    return result


# --- Upload -------------------------------------------------------------------------------------


async def test_site_engineer_member_uploads_and_values_are_extracted(client, people, project_id, storage, model, session_factory) -> None:  # noqa: F811
    response = await upload(client, people["headers"]["juan"], project_id)

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "needs_review"
    assert body["log_date"] == LOG_DATE
    assert body["cl_no"] == "0045"
    assert body["uploaded_by"] == "juan"
    assert body["extraction_model"] == "fake-gemini"
    assert body["ocr_text"] is None  # no separate OCR transcription any more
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
    # Low-confidence weather pm-1 and Mason are kept as read: only the CL No. and "Others (Specify)" are reviewed.
    assert body["values_to_review"] == 0

    # One model call, which received the scan itself with the form rules.
    (messages,) = model.calls
    assert messages[0].content == SYSTEM_PROMPT
    assert messages[1].content == [{"type": "text", "text": SCAN_INSTRUCTION}, {"type": "media", "mime_type": "image/png", "data": PNG}]
    assert model.schemas == [LlmLogbook]

    # The original scan is stored unchanged with its document row (type daily_logbook).
    async with session_factory() as session:
        document = (await session.execute(select(DocumentMetadata))).scalar_one()
    assert document.document_type == "daily_logbook"
    assert str(document.project_id) == project_id
    assert document.storage_key == f"daily_logbook/{body['file']['file_id']}.png"
    assert await storage.load(document.storage_key) == PNG
    assert body["file"] == {"file_id": str(document.file_id), "filename": "logbook.png", "content_type": "image/png", "size_bytes": len(PNG)}


def test_only_site_engineers_are_logbook_uploaders() -> None:
    assert LOGBOOK_UPLOADER_ROLES == (SITE_ENGINEER,)


@pytest.mark.parametrize("username", ["maria", "ana", "pedro", "nobody"])
async def test_only_site_engineers_may_upload(client, people, project_id, storage, model, session_factory, username) -> None:  # noqa: F811
    response = await upload(client, people["headers"][username], project_id)
    assert response.status_code == 403
    assert model.calls == []
    assert await counts(session_factory) == (0, 0)
    assert await stored_files(storage) == []


async def test_site_engineer_who_is_not_a_member_cannot_upload(client, people, project_id, storage, model, session_factory) -> None:  # noqa: F811
    response = await upload(client, people["headers"]["rosa"], project_id)
    assert response.status_code == 404
    assert response.json()["detail"] == "Project not found."
    assert model.calls == []
    assert await counts(session_factory) == (0, 0)


async def test_upload_requires_sign_in(client, project_id) -> None:
    assert (await upload(client, {}, project_id)).status_code == 401


@pytest.mark.parametrize(
    ("changes", "status"),
    [
        ({"log_date": "15/04/2026"}, 422),
        ({"log_date": ""}, 422),
        ({"filename": "logbook.docx"}, 400),
        ({"filename": "logbook.txt", "content": b"plain text"}, 400),
        ({"content": b"not a png"}, 400),
        ({"content": TOO_LARGE}, 413),
    ],
    ids=["bad-date", "no-date", "word-file", "text-file", "content-mismatch", "too-large-for-the-model"],
)
async def test_upload_input_is_checked_before_the_model(client, people, project_id, storage, model, session_factory, changes, status) -> None:  # noqa: F811
    if changes.get("content") is TOO_LARGE:
        # Built here, not as a parameter: 18 MB kept at collection time can exhaust memory.
        changes = {"content": PNG + b"x" * MAX_SCAN_BYTES}
    response = await upload(client, people["headers"]["juan"], project_id, **changes)
    assert response.status_code == status, response.text
    assert model.calls == []
    assert await counts(session_factory) == (0, 0)
    assert await stored_files(storage) == []


async def test_a_pdf_scan_is_sent_as_a_pdf(client, people, project_id, storage, model) -> None:  # noqa: F811
    response = await upload(client, people["headers"]["juan"], project_id, filename="logbook.pdf", content=PDF)
    assert response.status_code == 201, response.text
    assert model.calls[0][1].content[1] == {"type": "media", "mime_type": "application/pdf", "data": PDF}
    assert response.json()["file"]["content_type"] == "application/pdf"


async def test_an_unreadable_field_stays_empty_and_is_flagged(client, people, project_id, storage, model) -> None:  # noqa: F811
    model.answer = sample_answer(cl_no=v("", 0.1), manpower=[LlmManpower(role="Laborer", count=v("", 0.2)), LlmManpower(role="Mason", count=v("4"))])
    body = (await upload(client, people["headers"]["juan"], project_id)).json()
    assert body["data"]["clNo"] == {"value": "", "confidence": 0.1}  # not guessed
    assert body["data"]["manpower"] == {"Mason": {"value": "4", "confidence": 0.95}}  # the unread count is left out
    assert body["cl_no"] is None
    detail = await client.post(url(project_id, body["id"], "verify"), headers=people["headers"]["juan"], json={"data": body["data"]})
    assert detail.status_code == 409 and "CL No." in detail.json()["detail"]


# --- Viewing ----------------------------------------------------------------------------------


async def test_member_site_engineers_and_managers_can_view(client, people, project_id, storage) -> None:  # noqa: F811
    logbook = (await upload(client, people["headers"]["juan"], project_id)).json()
    # The admin manages accounts only and sees no logbook, scan or link.
    for path in (url(project_id), url(project_id, logbook["id"]), url(project_id, logbook["id"], "file"), url(project_id, logbook["id"], "links")):
        assert (await client.get(path, headers=people["headers"]["maria"])).status_code == 403, path
    for username in ("juan", "ana"):
        headers = people["headers"][username]
        listed = await client.get(url(project_id), headers=headers)
        assert listed.status_code == 200, (username, listed.text)
        assert [item["id"] for item in listed.json()] == [logbook["id"]]
        assert listed.json()[0]["values_to_review"] == 0
        detail = await client.get(url(project_id, logbook["id"]), headers=headers)
        assert detail.status_code == 200
        assert detail.json()["data"] == logbook["data"]
        scan = await client.get(url(project_id, logbook["id"], "file"), headers=headers)
        assert scan.status_code == 200
        assert scan.content == PNG
        assert scan.headers["content-type"] == "image/png"


async def test_contractors_see_no_logbooks_even_as_members(client, people, project_id, storage) -> None:  # noqa: F811
    # pedro is a member of the project: he sees its progress, but no logbook, scan or link.
    logbook = (await upload(client, people["headers"]["juan"], project_id)).json()
    pedro = people["headers"]["pedro"]
    for path in (url(project_id), url(project_id, logbook["id"]), url(project_id, logbook["id"], "file"), url(project_id, logbook["id"], "links")):
        assert (await client.get(path, headers=pedro)).status_code == 403, path
    assert (await client.get(f"/api/v1/projects/{project_id}", headers=pedro)).status_code == 200


async def test_non_members_cannot_view(client, people, project_id, storage) -> None:  # noqa: F811
    logbook = (await upload(client, people["headers"]["juan"], project_id)).json()
    for path in (url(project_id), url(project_id, logbook["id"]), url(project_id, logbook["id"], "file")):
        assert (await client.get(path, headers=people["headers"]["rosa"])).status_code == 404
        assert (await client.get(path, headers=people["headers"]["nobody"])).status_code == 403


async def test_logbook_scans_are_deleted_only_with_the_logbook_or_project(client, people, project_id, storage) -> None:  # noqa: F811
    logbook = (await upload(client, people["headers"]["juan"], project_id)).json()
    file_id = logbook["file"]["file_id"]
    # The former personal document endpoints are gone (NEW-11): no route deletes a project file.
    assert (await client.delete(f"/api/v1/documents/{file_id}", headers=people["headers"]["juan"])).status_code == 404
    assert (await client.delete(f"/api/v1/admin/documents/{file_id}", headers=people["headers"]["maria"])).status_code == 404
    assert (await client.get(url(project_id, logbook["id"], "file"), headers=people["headers"]["juan"])).status_code == 200


# --- Duplicate dates ---------------------------------------------------------------------------


async def test_a_second_upload_for_the_same_date_is_refused_without_the_model(client, people, project_id, storage, model, session_factory) -> None:  # noqa: F811
    await upload(client, people["headers"]["juan"], project_id)
    response = await upload(client, people["headers"]["juan"], project_id)
    assert response.status_code == 409
    assert "unverified logbook already exists" in response.json()["detail"]
    assert len(model.calls) == 1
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
    assert await stored_files(storage) == [PNG + b"rescanned"]
    assert (await client.get(url(project_id, first["id"]), headers=people["headers"]["juan"])).status_code == 404


async def test_a_verified_logbook_is_never_replaced(client, people, project_id, storage, model, session_factory) -> None:  # noqa: F811
    logbook = (await upload(client, people["headers"]["juan"], project_id)).json()
    verified = await client.post(url(project_id, logbook["id"], "verify"), headers=people["headers"]["juan"], json={"data": confirmed(logbook["data"])})
    assert verified.status_code == 200, verified.text

    response = await upload(client, people["headers"]["juan"], project_id, replace=True)
    assert response.status_code == 409
    assert "verified logbook already exists" in response.json()["detail"]
    assert len(model.calls) == 1
    assert await counts(session_factory) == (1, 1)
    assert (await client.get(url(project_id, logbook["id"]), headers=people["headers"]["juan"])).json()["status"] == "verified"


# --- Review and verification --------------------------------------------------------------------


async def test_review_and_verify_flow(client, people, project_id, storage, session_factory) -> None:  # noqa: F811
    juan = people["headers"]["juan"]
    logbook = (await upload(client, juan, project_id)).json()
    data = logbook["data"]

    # Only the CL No. and the "Others (Specify)" rows block verification while below the threshold;
    # low-confidence values elsewhere (weather pm-1, Mason) are kept as read.
    data["clNo"] = {"value": "0045", "confidence": 0.4}
    data["manpowerOthers"][0]["name"] = {"value": "Steel Man", "confidence": 0.5}
    refused = await client.post(url(project_id, logbook["id"], "verify"), headers=juan, json={"data": data})
    assert refused.status_code == 409
    assert "2 value(s) still need review" in refused.json()["detail"]
    assert "CL No." in refused.json()["detail"] and "Manpower others row 1 (role)" in refused.json()["detail"]
    assert "Manpower Mason" not in refused.json()["detail"] and "Weather pm-1" not in refused.json()["detail"]

    # The site engineer corrects values and saves a draft.
    data["manpower"]["Mason"] = {"value": "5", "confidence": 1}
    data["manpowerOthers"][0]["name"] = {"value": "Steel Man", "confidence": 1}
    saved = await client.put(url(project_id, logbook["id"]), headers=juan, json={"data": data})
    assert saved.status_code == 200, saved.text
    assert saved.json()["status"] == "needs_review"
    assert saved.json()["values_to_review"] == 1  # the CL No.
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
    assert body["extracted"]["clNo"] == {"value": "0045", "confidence": 0.95}  # the original reading is still there

    # A verified logbook is locked.
    assert (await client.put(url(project_id, logbook["id"]), headers=juan, json={"data": final})).status_code == 409
    assert (await client.post(url(project_id, logbook["id"], "verify"), headers=juan, json={"data": final})).status_code == 409
    assert (await client.delete(url(project_id, logbook["id"]), headers=juan)).status_code == 409
    # Verified once (the refused attempts are not recorded).
    [(_, actor, target, details)] = await audit_log(session_factory, "logbook_verified")
    assert (actor, target, details) == ("juan", logbook["id"], {"project_id": project_id, "log_date": body["log_date"]})


@pytest.mark.parametrize("username", ["maria", "ana", "pedro"])
async def test_only_site_engineers_review_verify_and_delete(client, people, project_id, storage, username) -> None:  # noqa: F811
    logbook = (await upload(client, people["headers"]["juan"], project_id)).json()
    headers = people["headers"][username]
    data = {"data": confirmed(logbook["data"])}
    assert (await client.put(url(project_id, logbook["id"]), headers=headers, json=data)).status_code == 403
    assert (await client.post(url(project_id, logbook["id"], "verify"), headers=headers, json=data)).status_code == 403
    assert (await client.delete(url(project_id, logbook["id"]), headers=headers)).status_code == 403
    assert (await client.get(url(project_id, logbook["id"]), headers=people["headers"]["juan"])).json()["status"] == "needs_review"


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
        (lambda d: d["manpower"].update({"Laborer": {"value": "18", "confidence": 1, "suggestion": "20"}}), "expected a value and a confidence"),
        (lambda d: d["visitors"][0].update({"name": {"value": "Visitor One", "confidence": 1, "suggestion": "V. One"}}), "expected a value and a confidence"),
        (lambda d: d["concerns"].update({"Issues/ Risk:": {"value": "x", "confidence": 1, "suggestion": 5}}), "suggestion must be text"),
    ],
    ids=["unknown-role", "bad-count", "unknown-equipment", "bad-status", "bad-slot", "bad-condition", "unknown-category", "bad-gender",
         "unknown-field", "other-date", "bad-confidence", "suggestion-on-a-count", "suggestion-on-a-name", "suggestion-not-text"],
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
    assert await stored_files(storage) == []


# --- Failures leave nothing behind ------------------------------------------------------------------


@pytest.mark.parametrize(
    "model_answer",
    [RuntimeError("Gemini 429 quota exceeded"), ConnectionError("Gemini unreachable"), "not a logbook", {"weather": "sunny"}],
    ids=["llm-quota", "llm-unreachable", "llm-bad-answer", "llm-answer-not-the-schema"],
)
async def test_nothing_is_saved_when_the_model_fails(client, people, project_id, storage, model, session_factory, model_answer) -> None:  # noqa: F811
    model.answer = model_answer
    response = await upload(client, people["headers"]["juan"], project_id)
    assert response.status_code == 503, response.text
    assert "extraction service is unavailable" in response.json()["detail"]
    assert "Gemini" not in response.text  # no internal error text
    assert await counts(session_factory) == (0, 0)
    assert await stored_files(storage) == []


async def test_a_model_that_does_not_answer_in_time_is_cut_off(client, people, project_id, storage, session_factory) -> None:  # noqa: F811
    slow = FakeModel(sample_answer(), delay=0.5)
    reader = LogbookReader(slow, model_name="fake-gemini", timeout_seconds=0.05)
    app.dependency_overrides[routes.get_logbook_reader] = lambda: reader
    response = await upload(client, people["headers"]["juan"], project_id)
    # The slow model would have returned a valid answer: the 503 comes from the timeout.
    assert response.status_code == 503
    assert "extraction service is unavailable" in response.json()["detail"]
    assert await counts(session_factory) == (0, 0)


# --- Gemini overloaded (503): the fallback model, then "Gemini is busy" ----------------------------


def overloaded() -> GeminiCallError:
    return GeminiCallError(ServiceUnavailable("This model is currently experiencing high demand."))


class FakeFallback:
    """Stands in for GeminiRestFallback (the second model, called through the REST API)."""

    model = "gemini-4-hydrogen"
    timeout_seconds = 90.0

    def __init__(self, answer) -> None:
        self.answer, self.calls = answer, []

    async def read(self, content, mime_type, *, timeout_seconds):
        self.calls.append((mime_type, timeout_seconds))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def use_reader(model_answer, fallback=None) -> FakeModel:
    fake = FakeModel(model_answer)
    reader = LogbookReader(fake, model_name="gemini-3.8-flash", fallback=fallback)
    app.dependency_overrides[routes.get_logbook_reader] = lambda: reader
    return fake


async def test_an_overloaded_model_is_replaced_once_by_the_fallback(client, people, project_id, storage, session_factory) -> None:  # noqa: F811
    fallback = FakeFallback(sample_answer())
    fake = use_reader(overloaded(), fallback)
    response = await upload(client, people["headers"]["juan"], project_id)
    assert response.status_code == 201, response.text
    assert response.json()["extraction_model"] == "gemini-4-hydrogen"  # the model that really read it
    assert len(fake.calls) == 1 and len(fallback.calls) == 1  # one attempt each, no hidden retries
    assert fallback.calls[0][0] == "image/png"
    assert await counts(session_factory) == (1, 1)


async def test_gemini_is_busy_when_the_fallback_fails_too(client, people, project_id, storage, session_factory) -> None:  # noqa: F811
    fallback = FakeFallback(GeminiRestError("gemini-4-hydrogen: HTTP 503: overloaded", 503))
    use_reader(overloaded(), fallback)
    response = await upload(client, people["headers"]["juan"], project_id)
    assert response.status_code == 503
    assert response.json()["detail"] == routes.GEMINI_BUSY
    assert len(fallback.calls) == 1
    assert await counts(session_factory) == (0, 0)
    assert await stored_files(storage) == []


async def test_gemini_is_busy_without_a_fallback(client, people, project_id, storage, session_factory) -> None:  # noqa: F811
    use_reader(overloaded())
    response = await upload(client, people["headers"]["juan"], project_id)
    assert (response.status_code, response.json()["detail"]) == (503, routes.GEMINI_BUSY)
    assert await counts(session_factory) == (0, 0)


@pytest.mark.parametrize(
    "error",
    [RuntimeError("Gemini unreachable"), "not a logbook"],
    ids=["unreachable", "not-the-schema"],
)
async def test_only_a_busy_or_slow_model_tries_the_fallback(client, people, project_id, storage, session_factory, error) -> None:  # noqa: F811
    fallback = FakeFallback(sample_answer())
    use_reader(error, fallback)
    response = await upload(client, people["headers"]["juan"], project_id)
    assert response.status_code == 503
    assert "extraction service is unavailable" in response.json()["detail"]
    assert fallback.calls == []
    assert await counts(session_factory) == (0, 0)


@pytest.mark.parametrize("slow", ["our-limit", "google-504"])
async def test_a_model_that_does_not_answer_in_time_is_tried_once_more_then_replaced_by_the_fallback(client, people, project_id, storage, session_factory, slow) -> None:  # noqa: F811
    fallback = FakeFallback(sample_answer())
    if slow == "our-limit":
        fake = FakeModel(sample_answer(), delay=0.5)  # would answer, but after the 0.05 s limit
    else:
        fake = FakeModel(GeminiCallError(DeadlineExceeded("Deadline expired before operation could complete.")))
    reader = LogbookReader(fake, model_name="gemini-3.8-flash", timeout_seconds=0.05, fallback=fallback)
    app.dependency_overrides[routes.get_logbook_reader] = lambda: reader
    response = await upload(client, people["headers"]["juan"], project_id)
    assert response.status_code == 201, response.text
    assert response.json()["extraction_model"] == "gemini-4-hydrogen"
    assert len(fake.calls) == 2 and len(fallback.calls) == 1  # the main model twice, then the fallback once
    assert await counts(session_factory) == (1, 1)


async def test_a_slow_model_that_answers_on_the_second_try_reads_the_scan(monkeypatch) -> None:
    fallback = FakeFallback(sample_answer())
    reader = LogbookReader(FakeModel(sample_answer()), model_name="gemini-3.8-flash", timeout_seconds=0.05, fallback=fallback)
    calls = {"n": 0}
    original = logbook_extraction.call_with_schema

    async def first_times_out(*args, **kwargs):  # Google's 504 on the first call, an answer on the second
        calls["n"] += 1
        if calls["n"] == 1:
            raise GeminiCallError(DeadlineExceeded("Deadline expired"))
        return await original(*args, **kwargs)

    monkeypatch.setattr(logbook_extraction, "call_with_schema", first_times_out)
    _, name = await reader.read_with_model(b"scan", "png")
    assert name == "gemini-3.8-flash" and calls["n"] == 2
    assert fallback.calls == []  # the fallback was not needed


async def test_a_busy_model_is_not_tried_twice() -> None:
    fallback = FakeFallback(sample_answer())
    fake = FakeModel(overloaded())
    reader = LogbookReader(fake, model_name="gemini-3.8-flash", fallback=fallback)
    _, name = await reader.read_with_model(b"scan", "png")
    assert name == "gemini-4-hydrogen"
    assert len(fake.calls) == 1 and len(fallback.calls) == 1


async def test_gemini_is_busy_when_the_fallback_also_fails_after_a_timeout(client, people, project_id, storage, session_factory) -> None:  # noqa: F811
    fallback = FakeFallback(GeminiRestError("gemini-4-hydrogen: no answer within 150 s"))
    reader = LogbookReader(FakeModel(GeminiCallError(DeadlineExceeded("Deadline expired"))), model_name="gemini-3.8-flash", fallback=fallback)
    app.dependency_overrides[routes.get_logbook_reader] = lambda: reader
    response = await upload(client, people["headers"]["juan"], project_id)
    assert (response.status_code, response.json()["detail"]) == (503, routes.GEMINI_BUSY)
    assert await counts(session_factory) == (0, 0)
    assert await stored_files(storage) == []


def test_the_time_limits_leave_the_fallback_room_within_the_upload() -> None:
    """The model 90 s, then up to 90 s per fallback, all within the 280 s budget and the 300 s the website waits."""
    assert (logbook_extraction.READING_TIMEOUT_SECONDS, logbook_extraction.FALLBACK_TIMEOUT_SECONDS) == (90.0, 90.0)
    assert logbook_extraction.READING_TIMEOUT_SECONDS + logbook_extraction.FALLBACK_TIMEOUT_SECONDS <= logbook_extraction.READING_BUDGET_SECONDS < 300
    assert LogbookReader(FakeModel(sample_answer()), model_name="m").timeout_seconds == 90.0
    assert GeminiRestFallback("k", model="gemini-4-hydrogen").timeout_seconds == 90.0


async def test_the_fallback_gets_only_the_time_that_is_left(monkeypatch) -> None:
    fallback = FakeFallback(sample_answer())
    reader = LogbookReader(FakeModel(overloaded()), model_name="gemini-3.8-flash", fallback=fallback)
    assert (await reader.read_with_model(PNG, "png"))[1] == "gemini-4-hydrogen"
    assert fallback.calls[-1][1] == 90.0  # a 503 comes back fast: the full fallback time
    monkeypatch.setattr(logbook_extraction, "READING_BUDGET_SECONDS", logbook_extraction.MIN_FALLBACK_SECONDS - 1)
    late = FakeFallback(sample_answer())
    with pytest.raises(LogbookReaderBusyError, match="no time left"):
        await LogbookReader(FakeModel(overloaded()), model_name="gemini-3.8-flash", fallback=late).read(PNG, "png")
    assert late.calls == []


class NamedFallback(FakeFallback):
    def __init__(self, model, answer) -> None:
        super().__init__(answer)
        self.model = model


async def test_busy_models_are_skipped_one_after_another_until_one_reads_the_scan() -> None:
    busy = NamedFallback("gemini-3.5-flash", GeminiRestError("gemini-3.5-flash: HTTP 503: overloaded", 503))
    limited = NamedFallback("gemini-flash-lite-latest", GeminiRestError("gemini-flash-lite-latest: HTTP 429: quota", 429))
    working = NamedFallback("gemini-4-hydrogen", sample_answer())
    main = FakeModel(GeminiCallError(ResourceExhausted("429 quota exceeded")))  # a rate limit also switches
    reader = LogbookReader(main, model_name="gemini-3.8-flash", fallbacks=[busy, limited, working])
    assert (await reader.read_with_model(PNG, "png"))[1] == "gemini-4-hydrogen"
    assert (len(main.calls), len(busy.calls), len(limited.calls), len(working.calls)) == (1, 1, 1, 1)
    # The next upload starts with the model that answered; the busy ones rest (tried last).
    assert (await reader.read_with_model(PNG, "png"))[1] == "gemini-4-hydrogen"
    assert (len(main.calls), len(busy.calls), len(limited.calls), len(working.calls)) == (1, 1, 1, 2)


async def test_a_rested_model_is_tried_first_again_after_the_cooldown(monkeypatch) -> None:
    fallback = FakeFallback(sample_answer())
    main = FakeModel(overloaded())
    reader = LogbookReader(main, model_name="gemini-3.8-flash", fallback=fallback)
    await reader.read(PNG, "png")
    monkeypatch.setattr(logbook_extraction, "BUSY_COOLDOWN_SECONDS", 0.0)
    reader._resting_until = {name: 0.0 for name in reader._resting_until}
    await reader.read(PNG, "png")
    assert len(main.calls) == 2


async def test_gemini_is_busy_only_when_every_model_failed() -> None:
    models = [NamedFallback(f"m{index}", GeminiRestError(f"m{index}: HTTP 503", 503)) for index in range(3)]
    reader = LogbookReader(FakeModel(overloaded()), model_name="gemini-3.8-flash", fallbacks=models)
    with pytest.raises(LogbookReaderBusyError, match="gemini-3.8-flash is busy.*m0 failed.*m1 failed.*m2 failed"):
        await reader.read(PNG, "png")
    assert [len(model.calls) for model in models] == [1, 1, 1]


async def test_the_fallback_request_sets_the_thinking_level_and_forces_the_schema() -> None:
    """The real REST request of GeminiRestFallback (no network: httpx.MockTransport)."""
    requests = []

    def reply(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        call = {"functionCall": {"name": "LlmLogbook", "args": sample_answer().model_dump()}}
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [call]}, "finishReason": "STOP"}]})

    fallback = GeminiRestFallback("test-key", model="gemini-4-hydrogen", transport=httpx.MockTransport(reply))
    assert await fallback.read(PNG, "image/png", timeout_seconds=30) == sample_answer()
    (request,) = requests
    assert request.url.path == "/v1beta/models/gemini-4-hydrogen:generateContent"
    assert request.headers["x-goog-api-key"] == "test-key" and "key=" not in str(request.url)
    body = json.loads(request.content)
    assert body["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "low"}
    assert body["toolConfig"] == {"functionCallingConfig": {"mode": "ANY", "allowedFunctionNames": ["LlmLogbook"]}}
    assert body["tools"][0]["functionDeclarations"][0]["name"] == "LlmLogbook"
    assert body["systemInstruction"]["parts"][0]["text"] == SYSTEM_PROMPT
    text, scan = body["contents"][0]["parts"]
    assert text == {"text": SCAN_INSTRUCTION}
    assert scan["inlineData"] == {"mimeType": "image/png", "data": base64.b64encode(PNG).decode("ascii")}


@pytest.mark.parametrize(
    ("status", "payload", "error"),
    [
        (503, {"error": {"code": 503, "message": "overloaded"}}, GeminiRestError),
        (200, {"candidates": [{"content": {"parts": [{"text": "I see a logbook."}]}, "finishReason": "STOP"}]}, SchemaAnswerError),
    ],
    ids=["http-503", "plain-text"],
)
async def test_the_fallback_raises_when_it_cannot_read(status, payload, error) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(status, json=payload))
    with pytest.raises(error):
        await GeminiRestFallback("test-key", model="gemini-4-hydrogen", transport=transport).read(PNG, "image/png", timeout_seconds=30)


async def test_a_failed_replacement_keeps_the_existing_draft(client, people, project_id, storage, model, session_factory) -> None:  # noqa: F811
    first = (await upload(client, people["headers"]["juan"], project_id)).json()
    model.answer = RuntimeError("Gemini unavailable")
    response = await upload(client, people["headers"]["juan"], project_id, replace=True)
    assert response.status_code == 503
    assert await counts(session_factory) == (1, 1)
    assert (await client.get(url(project_id, first["id"]), headers=people["headers"]["juan"])).status_code == 200
    assert len(await stored_files(storage)) == 1


async def test_the_reader_refuses_other_files_and_oversized_scans() -> None:
    reader = LogbookReader(FakeModel(sample_answer()), model_name="fake-gemini")
    with pytest.raises(LogbookExtractionUnavailableError):
        await reader.read(b"x", "docx")
    with pytest.raises(LogbookExtractionUnavailableError):
        await reader.read(b"x" * (MAX_SCAN_BYTES + 1), "png")
    assert (await reader.read(PNG, "PNG")).clock_found is True


async def test_the_reader_forces_the_schema_call_and_sends_the_scan(caplog) -> None:
    """The real request (no network) for a gemini-3.x name: LlmLogbook is the one function the
    model must call, and the scan goes with it as inline image data."""
    fake = FakeModel(sample_answer())
    await LogbookReader(fake, model_name="fake-gemini").read(PNG, "png")
    assert fake.tool_choices == ["LlmLogbook"]

    args = sample_answer().model_dump()
    llm, client = real_model_replying(gemini_reply(call={"name": "LlmLogbook", "args": args}))
    assert await LogbookReader(llm, model_name="gemini-3.5-flash").read(PNG, "png") == sample_answer()
    (request,) = client.requests
    config = request.tool_config.function_calling_config
    assert (config.mode.name, list(config.allowed_function_names)) == ("ANY", ["LlmLogbook"])
    (content,) = request.contents
    assert content.parts[0].text == SCAN_INSTRUCTION
    assert (content.parts[1].inline_data.mime_type, content.parts[1].inline_data.data) == ("image/png", PNG)

    # A plain-text reply cannot be read, is logged, and is not asked again.
    llm, client = real_model_replying(gemini_reply(text="I see a logbook.", finish="STOP"))
    with pytest.raises(LogbookExtractionUnavailableError, match="OutputParser"):
        await LogbookReader(llm, model_name="gemini-3.5-flash").read(PNG, "png")
    assert len(client.requests) == 1
    assert any("Gemini logbook reading: no answer in the schema LlmLogbook" in r.getMessage() for r in caplog.records)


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
        activities=[LlmActivity(category="Landscaping", text=t("Planting")), LlmActivity(category="electrical works", text=t("Conduits"))],
        concerns=[LlmConcern(label="Safety:", text=t("Helmets"))],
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
        manpower_others=[LlmManpowerOther(name=t(""), count=v("3"))],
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
    # Flagged values stay as read; only the "Others (Specify)" row blocks verification.
    assert values_needing_review(data) == ["Manpower others row 1 (role)"]


def test_missing_values_stay_empty() -> None:
    data, issues = validate_extraction(LlmLogbook(), log_date=date(2026, 4, 15))
    assert data == {
        "clNo": {"value": "", "confidence": 0.0}, "date": {"value": "", "confidence": 0.0}, "weather": {}, "weatherConfidence": {},
        "manpower": {}, "manpowerOthers": [], "equipment": {}, "equipmentOthers": [], "activities": {}, "visitors": [], "concerns": {},
        "weatherUnread": True,  # the model did not say it saw the clock
    }
    assert issues == ["Weather: the clock was not found on the scan; left empty for review."]
    assert values_needing_review(data) == ["CL No.", WEATHER_UNREAD_LABEL]  # the reviewer confirms even a blank CL No.
    # Blank values the model returned are dropped too, never filled in.
    answer = sample_answer(manpower=[LlmManpower(role="Laborer", count=v(""))], activities=[LlmActivity(category="Electrical Works", text=t("  "))],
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
        activities=[LlmActivity(category="Accessibility Features", text=t(f"Ramp {n}")) for n in range(7)],
        manpower_others=[LlmManpowerOther(name=t(f"Role {n}"), count=v("1")) for n in range(3)],
        equipment_others=[LlmEquipmentOther(name=t(f"Tool {n}"), status=v("x"), units=v("1")) for n in range(5)],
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


# --- Weather clock (read in the same call) -------------------------------------------------------------


async def test_the_weather_clock_is_read_from_the_scan(client, people, project_id, storage, model) -> None:  # noqa: F811
    model.answer = sample_answer(weather=[LlmWeatherSlot(slot="am-8", condition="fair", confidence=0.95), LlmWeatherSlot(slot="pm-0", condition="green", confidence=0.9),
                                          LlmWeatherSlot(slot="pm-3", condition="blue", confidence=0.85)])
    body = (await upload(client, people["headers"]["juan"], project_id)).json()
    assert body["data"]["weather"] == {"am-8": "fair", "pm-0": "cloudy", "pm-3": "rainy_shower"}
    assert body["data"]["weatherConfidence"] == {"am-8": 0.95, "pm-0": 0.9, "pm-3": 0.85}
    assert "weatherUnread" not in body["data"]


async def test_unknown_slots_and_colours_from_the_clock_are_dropped(client, people, project_id, storage, model) -> None:  # noqa: F811
    model.answer = sample_answer(weather=[LlmWeatherSlot(slot=s, condition=c, confidence=k) for s, c, k in
                                          (("am-12", "fair", 0.9), ("pm-2", "purple", 0.9), ("noon", "red", 0.9), ("am-3", "red", 0.88))])
    body = (await upload(client, people["headers"]["juan"], project_id)).json()
    assert body["data"]["weather"] == {"am-3": "heavy_rain"}
    issues = " ".join(body["extraction_issues"])
    assert "'am-12' is not an hour slot" in issues and "'purple' is not a legend condition" in issues and "'noon' is not an hour slot" in issues


async def test_uncoloured_clock_stays_empty_without_a_flag(client, people, project_id, storage, model) -> None:  # noqa: F811
    model.answer = sample_answer(weather=[])
    body = (await upload(client, people["headers"]["juan"], project_id)).json()
    assert body["data"]["weather"] == {} and body["data"]["weatherConfidence"] == {}
    assert "weatherUnread" not in body["data"]


async def test_a_clock_not_found_keeps_the_logbook_with_weather_flagged(client, people, project_id, storage, model, session_factory) -> None:  # noqa: F811
    juan = people["headers"]["juan"]
    model.answer = sample_answer(clock_found=False, weather=[LlmWeatherSlot(slot="am-1", condition="fair", confidence=0.9)])
    response = await upload(client, juan, project_id)

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["data"]["weather"] == {} and body["data"]["weatherUnread"] is True  # segments of an unseen clock are ignored
    assert "Weather: the clock was not found on the scan; left empty for review." in body["extraction_issues"]
    assert body["data"]["manpower"]["Laborer"] == {"value": "18", "confidence": 0.95}  # the rest is saved
    assert await counts(session_factory) == (1, 1)

    # Verify is refused until the site engineer has dealt with the weather.
    data = confirmed(body["data"])
    refused = await client.post(url(project_id, body["id"], "verify"), headers=juan, json={"data": data})
    assert refused.status_code == 409
    assert WEATHER_UNREAD_LABEL in refused.json()["detail"]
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


# --- Suggested corrections (spelling and construction abbreviations) ---------------------------------


def test_suggestions_are_kept_beside_the_value_only_on_free_text() -> None:
    answer = sample_answer(
        manpower_others=[LlmManpowerOther(name=t("Steelman", suggestion="Steel Man"), count=v("5"))],
        equipment_others=[LlmEquipmentOther(name=t("Grss Cutter", 0.7, suggestion="Grass Cutter"), status=v("✓"), units=v("1"))],
        activities=[
            LlmActivity(category="Civil/ Structural Works", text=t("Pourng of conc. ftg.", 0.9, suggestion="Pouring of concrete footing")),
            LlmActivity(category="Civil/ Structural Works", text=t("Installation of RSB", suggestion="Installation of RSB")),  # same: no suggestion
            LlmActivity(category="Civil/ Structural Works", text=t("TILE  WORKS", suggestion="Tile Works")),  # only case and spacing: no suggestion
            LlmActivity(category="Civil/ Structural Works", text=t("tie - works", suggestion="Tie works")),  # only punctuation
            LlmActivity(category="Electrical Works", text=t("wire & wiring devices", suggestion="Wire and wiring devices")),  # only & / and
            LlmActivity(category="Civil/ Structural Works", text=t("Steel Scaffoldings", suggestion="Steel Scaffolding")),  # only the plural
            LlmActivity(category="Civil/ Structural Works", text=t("Piling CHB", suggestion="Piling Concrete Hollow Block")),  # an abbreviation: kept
            LlmActivity(category="Electrical Works", text=t("", 0.2, suggestion="Conduit installation")),  # nothing read: no suggestion
        ],
        concerns=[LlmConcern(label="Issues/ Risk:", text=t("Afternoon rain", suggestion="  "))],
    )
    data, _ = validate_extraction(answer, log_date=date(2026, 4, 15))
    assert data["manpowerOthers"][0]["name"] == {"value": "Steelman", "confidence": 0.95, "suggestion": "Steel Man"}
    assert data["equipmentOthers"][0]["name"] == {"value": "Grss Cutter", "confidence": 0.7, "suggestion": "Grass Cutter"}
    assert data["activities"] == {"Civil/ Structural Works": [
        {"value": "Pourng of conc. ftg.", "confidence": 0.9, "suggestion": "Pouring of concrete footing"},  # value kept exactly as written
        {"value": "Installation of RSB", "confidence": 0.95},
        {"value": "TILE WORKS", "confidence": 0.95},
        {"value": "tie - works", "confidence": 0.95},
        {"value": "Steel Scaffoldings", "confidence": 0.95},
        {"value": "Piling CHB", "confidence": 0.95, "suggestion": "Piling Concrete Hollow Block"},
    ], "Electrical Works": [
        {"value": "wire & wiring devices", "confidence": 0.95},
    ]}
    assert data["concerns"] == {"Issues/ Risk:": {"value": "Afternoon rain", "confidence": 0.95}}
    # A suggestion never counts as a confirmation: confidence still decides what must be reviewed.
    assert "Equipment others row 1 (name)" in values_needing_review(data)
    # Counts, dates, CL No., statuses and visitors cannot carry a suggestion at all.
    for schema in (LlmValue, LlmWeatherSlot, LlmManpower, LlmEquipment, LlmVisitor):
        assert "suggestion" not in schema.model_fields
        assert all(field.annotation is not LlmText for field in schema.model_fields.values())


def test_a_number_under_others_is_not_a_role_and_gets_no_suggestion() -> None:
    """Only "12" written on the Others (Specify) row: the number, an empty role to fill in, no guessed role."""
    answer = sample_answer(
        manpower_others=[LlmManpowerOther(name=t("12", suggestion="Helper"), count=v("12"))],
        equipment_others=[LlmEquipmentOther(name=t("1", suggestion="Generator"), status=v("✓"), units=v("1"))],
    )
    data, issues = validate_extraction(answer, log_date=date(2026, 4, 15))
    assert data["manpowerOthers"] == [{"name": {"value": "", "confidence": 0.0}, "count": {"value": "12", "confidence": 0.95}}]
    assert data["equipmentOthers"][0]["name"] == {"value": "", "confidence": 0.0}
    assert "Manpower others row 1 (role)" in values_needing_review(data)
    assert any("without a role" in issue for issue in issues)


def test_concerns_read_in_parts_join_their_suggestions() -> None:
    answer = sample_answer(concerns=[
        LlmConcern(label="Issues/ Risk:", text=t("Lack of", suggestion="")),
        LlmConcern(label="Issues/ Risk:", text=t("CHB supply", suggestion="Concrete Hollow Block supply")),
    ])
    data, _ = validate_extraction(answer, log_date=date(2026, 4, 15))
    assert data["concerns"]["Issues/ Risk:"] == {"value": "Lack of CHB supply", "confidence": 0.3, "suggestion": "Lack of Concrete Hollow Block supply"}


async def test_a_suggestion_is_accepted_or_dropped_by_the_site_engineer(client, people, project_id, storage, model) -> None:  # noqa: F811
    juan = people["headers"]["juan"]
    model.answer = sample_answer(activities=[
        LlmActivity(category="Civil/ Structural Works", text=t("Pourng of conc. ftg.", suggestion="Pouring of concrete footing")),
        LlmActivity(category="Civil/ Structural Works", text=t("Instl of CHB", suggestion="Installation of Concrete Hollow Block")),
    ])
    logbook = (await upload(client, juan, project_id)).json()
    lines = logbook["data"]["activities"]["Civil/ Structural Works"]
    assert lines[0]["suggestion"] == "Pouring of concrete footing"

    # A saved draft keeps a suggestion that has not been decided yet.
    saved = await client.put(url(project_id, logbook["id"]), headers=juan, json={"data": logbook["data"]})
    assert saved.status_code == 200, saved.text
    assert saved.json()["data"]["activities"]["Civil/ Structural Works"][1]["suggestion"] == "Installation of Concrete Hollow Block"

    # The first suggestion is accepted; the second is left undecided and is dropped at verification.
    data = confirmed(saved.json()["data"])
    data["activities"]["Civil/ Structural Works"] = [
        {"value": "Pouring of concrete footing", "confidence": 1},
        {"value": "Instl of CHB", "confidence": 1, "suggestion": "Installation of Concrete Hollow Block"},
    ]
    verified = await client.post(url(project_id, logbook["id"], "verify"), headers=juan, json={"data": data})
    assert verified.status_code == 200, verified.text
    body = verified.json()
    assert body["data"]["activities"]["Civil/ Structural Works"] == [
        {"value": "Pouring of concrete footing", "confidence": 1.0},
        {"value": "Instl of CHB", "confidence": 1.0},
    ]
    assert "suggestion" not in str(body["data"])
    # The machine reading keeps the value as written with its suggestion (for measuring accuracy).
    assert body["extracted"]["activities"]["Civil/ Structural Works"][0] == {"value": "Pourng of conc. ftg.", "confidence": 0.95, "suggestion": "Pouring of concrete footing"}


def test_without_suggestions_removes_only_suggestions() -> None:
    data = {"activities": {"Electrical Works": [{"value": "a", "confidence": 1, "suggestion": "b"}]}, "weather": {"am-7": "fair"}, "manpowerOthers": []}
    assert without_suggestions(data) == {"activities": {"Electrical Works": [{"value": "a", "confidence": 1}]}, "weather": {"am-7": "fair"}, "manpowerOthers": []}


def test_the_glossary_is_loaded_into_the_prompt(tmp_path) -> None:
    glossary = load_glossary()
    assert ("RSB", "Reinforcing Steel Bar") in glossary and ("CHB", "Concrete Hollow Block") in glossary
    assert ("MEPF", "Mechanical, Electrical, Plumbing and Fire Protection") in glossary  # quoted commas
    assert all(term.lower() != "term" for term, _ in glossary)  # the header row is not an entry
    assert "- RSB: Reinforcing Steel Bar" in SYSTEM_PROMPT
    assert "The value always stays exactly as written" in SYSTEM_PROMPT

    sample = tmp_path / "glossary.csv"
    sample.write_text("# comment\nterm,meaning\nconc.,Concrete\n\nbad row\n,empty term\n", encoding="utf-8")
    assert load_glossary(sample) == [("conc.", "Concrete")]
    assert load_glossary(tmp_path / "missing.csv") == []
    assert "(no glossary available)" in build_system_prompt([])
