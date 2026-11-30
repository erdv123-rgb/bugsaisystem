"""The project knowledge index and retriever (Stage 3): the records built from the database, their
re-indexing on every change (only changed records embedded), the access scope inside every Qdrant
call, the two fixed retrievals for the Daily Memorandum and the Catch-up Plan with their similar
part, and the rebuild and report commands.

Qdrant is in memory and the embeddings are the deterministic fake of conftest (counted here). The
project (PRJ-LOG) has A1 "Excavation for footings" (10 days, 2026-01-05..01-14) and B2 "Pouring
of footing concrete" (5 days after A1). juan (site engineer) and pedro (contractor) are members;
rosa (site engineer) is not; ana is a manager, maria the admin.
"""

import argparse
import uuid
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from qdrant_client.http.models import Filter

from rag_backend.api import routes
from rag_backend.database.models import User
from rag_backend.main import app
from rag_backend.services import local_time
from rag_backend.services import project_index
from rag_backend.services.project_index import ProjectIndexer, ProjectRecordStore, ProjectSyncError
from rag_backend.services.progress import SwaAnchor, SwaStep
from rag_backend.services.project_records import LOGBOOK_RECORD_TYPES, RECORD_TYPES, ProjectRecord, point_id, progress_records, remaining
from rag_backend.services.project_retriever import (
    MAX_SIMILAR,
    REQUIRED,
    SIMILAR,
    SIMILAR_PER_ACTIVITY,
    ProjectRecordRetriever,
    RecordScope,
    scope_for_account,
)
from rag_backend import reindex_projects, retrieval_report
from sqlalchemy import select

from conftest import FakeEmbeddingService, FakeReranker
from test_daily_logbooks import model, project_id, storage  # noqa: F401
from test_progress_api import CIVIL, link, links_url, logbook_with_lines, proposals, save_activities
from test_project_members import create_project, people  # noqa: F401
from test_swa_upload import gents_workbook, swa_url, upload_file

COLLECTION = "project_records"


class CountingEmbeddings(FakeEmbeddingService):
    """The fake embeddings, counting what is embedded."""

    def __init__(self) -> None:
        self.embedded: list[list[str]] = []
        self.queries: list[str] = []

    def embed_texts(self, chunks):
        self.embedded.append(list(chunks))
        return super().embed_texts(chunks)

    def embed_query(self, query):
        self.queries.append(query)
        return super().embed_query(query)

    def texts_since(self, mark: int) -> list[str]:
        return [text for batch in self.embedded[mark:] for text in batch]


class QuotaEmbeddings(CountingEmbeddings):
    """Refuses its n-th embed_texts call as the Gemini free tier does (429)."""

    def __init__(self, fail_on_call: int) -> None:
        super().__init__()
        self.fail_on_call = fail_on_call

    def embed_texts(self, chunks):
        if len(self.embedded) + 1 == self.fail_on_call:
            self.embedded.append(list(chunks))
            raise RuntimeError("429 You exceeded your current quota")
        return super().embed_texts(chunks)


class SpyReranker(FakeReranker):
    def __init__(self) -> None:
        self.calls: list[tuple[str, int, int]] = []

    def rerank(self, query, documents, top_n=5):
        self.calls.append((query, len(documents), top_n))
        return super().rerank(query, documents, top_n)


@pytest.fixture
def embedder(client):
    fake = CountingEmbeddings()
    app.dependency_overrides[routes.get_embedding_service] = lambda: fake
    return fake


@pytest.fixture
def store(vector_store):
    return ProjectRecordStore(vector_store.client, COLLECTION)


def payloads(store: ProjectRecordStore, project, record_type: str | None = None) -> list[dict]:
    points = store.scroll(Filter(must=[{"key": "project_id", "match": {"value": str(project)}}]))
    return [point.payload for point in points if record_type is None or point.payload["record_type"] == record_type]


def texts(store, project, record_type) -> list[str]:
    return sorted(payload["text"] for payload in payloads(store, project, record_type))


async def records_setup(client, people, project, model):  # noqa: F811
    """Schedule; logbook 01-10 verified (line 0 approved as A1, line 1 matched to no activity, rejected);
    logbook 01-12 verified (line 0 pending, line 1 rejected); logbook 01-13 not verified; the
    manager's SWA as of 01-10 (A1 10%, total 6.67%: the actual)."""
    juan = people["headers"]["juan"]
    await save_activities(client, people, project)
    model.matching.answer = proposals(("L1", "A1", 0.92), ("L2", "", 0.9))
    first = (await logbook_with_lines(client, people, project, model, "2026-01-10", ["A1 excavation of footings", "Housekeeping"]))["id"]
    assert (await link(client, juan, project, first, 0, link_type="activity", activity_code="A1")).status_code == 200
    housekeeping = await client.post(links_url(project, first).replace("/links", "/matches/reject"), headers=juan, json={"category": CIVIL, "line_index": 1})
    assert housekeeping.status_code == 200
    model.matching.answer = proposals(("L1", "B2", 0.8), ("L2", "A1", 0.9))
    second = (await logbook_with_lines(client, people, project, model, "2026-01-12", ["Pouring of footing concrete", "Rebar cutting near A1"]))["id"]
    rejected = await client.post(links_url(project, second).replace("/links", "/matches/reject"), headers=juan, json={"category": CIVIL, "line_index": 1})
    assert rejected.status_code == 200
    await logbook_with_lines(client, people, project, model, "2026-01-13", ["Unverified pouring of slab S1"], verify=False)
    await save_swa(client, people, project, "2026-01-10")
    return first, second


async def save_swa(client, people, project, as_of: str) -> None:  # noqa: F811
    """The manager saves the SWA through the API (the records are re-indexed): A1 5 of 50 cu.m.
    (weighted 6.67% of its Wt. 66.67%, i.e. 10%), B2 nothing; total 6.67%."""
    ana = people["headers"]["ana"]
    content = gents_workbook([("A1", "Excavation", 50, "cu.m.", 50, 7500, 0.6667, 0, 5, 5), ("B2", "Pouring", 1, "l.s", 1, 2500, 0.3333, 0, 0, 0)], total=6.67)
    preview = await client.post(swa_url(project, "preview"), headers=ana, **upload_file(content, as_of=as_of))
    assert preview.status_code == 200 and preview.json()["can_save"], preview.text
    saved = await client.post(swa_url(project), headers=ana, **upload_file(content, as_of=as_of, file_hash=preview.json()["file_hash"]))
    assert saved.status_code == 201, saved.text


def retriever_for(store, embedder, scope, reranker=None) -> ProjectRecordRetriever:
    return ProjectRecordRetriever(store=store, embedding_service=embedder, rerank_service=reranker or SpyReranker(), scope=scope)


async def scope_of(session_factory, username: str) -> RecordScope:
    async with session_factory() as session:
        user = (await session.execute(select(User).where(User.username == username))).scalar_one()
        return await scope_for_account(user, session)


# --- Indexing -------------------------------------------------------------------------------------


async def test_each_record_type_is_indexed_and_unapproved_data_never_is(client, people, project_id, model, embedder, store) -> None:  # noqa: F811
    first, second = await records_setup(client, people, project_id, model)
    counts = store.counts(project_id)
    assert counts == {
        "project": 1, "activity": 2, "logbook": 2, "logbook_manpower": 2, "logbook_equipment": 2, "logbook_weather": 2, "logbook_concerns": 2,
        "line_match": 1, "project_progress": 1, "activity_progress": 2,
    }

    (project,) = payloads(store, project_id, "project")
    assert project["text"].startswith("Project PRJ-LOG: ")
    assert "No contract amount is stored for the project." in project["text"]
    a1 = next(p for p in payloads(store, project_id, "activity") if p["activity_code"] == "A1")
    assert a1["text"].startswith("Activity A1: Excavation for footings. Planned 2026-01-05 to 2026-01-14, No. of Days 10. Predecessors: none.")
    b2 = next(p for p in payloads(store, project_id, "activity") if p["activity_code"] == "B2")
    assert b2["predecessors"] == ["A1"] and b2["day"] == date(2026, 1, 15).toordinal() and b2["finish_day"] == date(2026, 1, 19).toordinal()

    # Only the verified logbooks; the unverified one is nowhere in the index.
    assert sorted(p["date"] for p in payloads(store, project_id, "logbook")) == ["2026-01-10", "2026-01-12"]
    logbook = next(p for p in payloads(store, project_id, "logbook") if p["date"] == "2026-01-10")
    assert "Civil/ Structural Works: A1 excavation of footings; Housekeeping" in logbook["text"]
    assert "Weather: 7:00 A.M. Fair" in logbook["text"] and "Manpower: Laborer 18, Mason 4, Steel Man 5" in logbook["text"]
    assert "Dump Truck 2 units (operational)" in logbook["text"]
    assert not any("Unverified pouring" in p["text"] for p in payloads(store, project_id))

    # The sections the other Daily Memo types read: rows in the metadata, the same metadata as the logbook.
    (manpower,) = [p for p in payloads(store, project_id, "logbook_manpower") if p["date"] == "2026-01-10"]
    assert manpower["rows"] == [["Laborer", 18], ["Mason", 4], ["Steel Man", 5]] and manpower["cl_no"] == "0045"
    assert manpower["text"] == "Manpower on 2026-01-10 (verified Daily Logbook of 2026-01-10, CL No. 0045): Laborer 18; Mason 4; Steel Man 5."
    assert manpower["source_id"] == manpower["logbook_id"] == first
    (equipment,) = [p for p in payloads(store, project_id, "logbook_equipment") if p["date"] == "2026-01-10"]
    assert equipment["rows"] == [["Dump Truck", 2, "operational"]]
    (weather,) = [p for p in payloads(store, project_id, "logbook_weather") if p["date"] == "2026-01-10"]
    assert weather["ranges"] == [[7, 8, "fair"], [13, 14, "rainy_shower"]] and weather["day"] == date(2026, 1, 10).toordinal()
    (concerns,) = [p for p in payloads(store, project_id, "logbook_concerns") if p["date"] == "2026-01-10"]
    assert concerns["rows"] == [["Issues/ Risk:", "Afternoon rain."]]

    # Only the approved link to an activity: not pending or rejected.
    (match,) = payloads(store, project_id, "line_match")
    assert match["text"] == (
        'On 2026-01-10 (verified Daily Logbook, Civil/ Structural Works), the line "A1 excavation of footings" was approved as work on '
        "activity A1 (Excavation for footings) by juan."
    )
    assert (match["activity_code"], match["date"], match["logbook_id"]) == ("A1", "2026-01-10", first)
    assert not any("Rebar cutting" in p["text"] or "Housekeeping" in p["text"] for p in payloads(store, project_id, "line_match"))

    # Metadata for citing, and the progress as of today.
    for payload in payloads(store, project_id):
        assert {"project_id", "project_code", "record_type", "date", "activity_code", "source_id", "text", "text_hash"} <= set(payload)
        assert payload["project_code"] == "PRJ-LOG" and payload["record_type"] in RECORD_TYPES
    today = local_time.today().isoformat()
    (progress,) = payloads(store, project_id, "project_progress")
    assert progress["as_of"] == today and progress["text"].startswith(f"As of {today}, project PRJ-LOG: planned 100%, actual ")
    a1_progress = next(p for p in payloads(store, project_id, "activity_progress") if p["activity_code"] == "A1")
    assert a1_progress["behind"] is True and a1_progress["late_critical"] is True
    assert "Remaining (estimated from the actual %): 9 of 10 work days." in a1_progress["text"]


def test_remaining_work_days_and_amount_are_estimated_from_the_actual_percent() -> None:
    assert remaining(10, 50000.0, 10.0) == (9, 45000.0)
    assert remaining(10, None, 0.0) == (10, None)
    assert remaining(7, 700.0, 100.0) == (0, 0.0)
    assert remaining(3, 90.0, 100 / 3) == (2, 60.0)  # 1 of 3 days done: 2 left
    assert remaining(32, 3200.0, 100 / 32) == (31, 3100.0)  # 1046-B: 1 of 32 days done: 31 left
    assert remaining(10, None, 15.0) == (9, None)  # 8.5 days left: 9 work days
    # Only a 2-decimal % at hand: its days are rounded to 1 decimal before rounding up.
    assert remaining(3, 90.0, 33.33, unrounded=False) == (2, 60.0)  # 2.0001 days: 2
    assert remaining(32, None, 3.12, unrounded=False) == (31, None)  # 31.0016 days: 31
    assert remaining(10, None, 15.0, unrounded=False) == (9, None)


def test_the_remaining_days_in_the_record_come_from_the_unrounded_actual_percent() -> None:
    # 1046-B: 32 work days, 3.125% on the SWA (shown as 3.12%) -> 31 left, not 32.
    as_of = date(2026, 10, 28)
    work_day = SimpleNamespace(log_date=date(2026, 3, 30), heavy_rain_hours=0, lines=())
    swa = SwaAnchor(date(2026, 3, 31), 0.04, {"1046-B": 100 / 32})
    row = SimpleNamespace(
        code="1046-B", description="CHB Load Bearing (inc. RSB), 200mm", is_critical=False, planned_percent=100.0,
        actual_percent=3.12, slippage=-96.88, work_days=[work_day], actual_start=swa.as_of, actual_finish=None,
        forecast_finish=as_of, delay_days=89, late_critical=False, swa_steps=[SwaStep(swa.as_of, 100 / 32)],
    )
    progress = SimpleNamespace(
        as_of=as_of, work_days_counted=1, planned_percent=100.0, actual_percent=3.12, slippage=-96.88, status="critical",
        weighting="amount", late_critical=[], activities=[row], swa=swa, has_actual=True,
    )
    project = SimpleNamespace(id=uuid.uuid4(), project_code="25PlU02")
    activity = SimpleNamespace(code="1046-B", duration_days=32, amount=1162694.53, sort_order=1)

    records = progress_records(project, progress, [activity], verified_logbooks=1, last_verified=work_day.log_date)

    (text,) = [record.text for record in records if record.record_type == "activity_progress"]
    assert "actual 3.12%" in text
    assert "Remaining (estimated from the actual %): 31 of 32 work days, amount 1,126,360.33 of 1,162,694.53." in text


async def test_every_trigger_reindexes_the_project_embedding_only_changed_records(client, people, project_id, model, embedder, store, session_factory) -> None:  # noqa: F811
    juan, ana = people["headers"]["juan"], people["headers"]["ana"]
    assert store.counts(project_id) == {"project": 1}  # project created

    # Schedule import: the activities and progress.
    await save_activities(client, people, project_id)
    assert store.counts(project_id) == {"project": 1, "activity": 2, "project_progress": 1, "activity_progress": 2}
    activity_texts = texts(store, project_id, "activity")

    # Verify: the logbook record; the activities are not embedded again.
    mark = len(embedder.embedded)
    model.matching.answer = proposals(("L1", "A1", 0.92), ("L2", "A1", 0.9))
    logbook = (await logbook_with_lines(client, people, project_id, model, "2026-01-10", ["A1 excavation of footings", "A1 backfill"]))["id"]
    embedded = embedder.texts_since(mark)
    assert any(text.startswith("Verified Daily Logbook of 2026-01-10") for text in embedded)
    assert not set(activity_texts) & set(embedded) and store.counts(project_id)["logbook"] == 1

    # Approve: the line_match record (and the changed progress), nothing else.
    mark = len(embedder.embedded)
    approved = await link(client, juan, project_id, logbook, 0, link_type="activity", activity_code="A1")
    embedded = embedder.texts_since(mark)
    assert [text for text in embedded if text.startswith("On 2026-01-10")] == texts(store, project_id, "line_match")
    assert not set(activity_texts) & set(embedded) and not any(text.startswith("Verified Daily Logbook") for text in embedded)

    # Change it to B2, then undo it: the record follows, then goes.
    await link(client, juan, project_id, logbook, 0, link_type="activity", activity_code="B2")
    assert "activity B2 (Pouring of footing concrete)" in texts(store, project_id, "line_match")[0]
    link_id = approved.json()["lines"][0]["link"]["id"]
    assert (await client.delete(links_url(project_id, logbook, link_id), headers=juan)).status_code == 200
    assert "line_match" not in store.counts(project_id)

    # Bulk approve, then reject one.
    batch = await client.put(links_url(project_id, logbook, "batch"), headers=juan, json={"links": [
        {"category": CIVIL, "line_index": 0, "link_type": "activity", "activity_code": "A1"},
        {"category": CIVIL, "line_index": 1, "link_type": "activity", "activity_code": "A1"},
    ]})
    assert batch.status_code == 200 and store.counts(project_id)["line_match"] == 2
    rejected = await client.post(links_url(project_id, logbook).replace("/links", "/matches/reject"), headers=juan, json={"category": CIVIL, "line_index": 1})
    assert rejected.status_code == 200 and store.counts(project_id)["line_match"] == 1

    # A sync without changes embeds nothing.
    mark = len(embedder.embedded)
    result = await ProjectIndexer(store, embedder, session_factory, routes.load_project_progress).sync_project(project_id)
    assert (result.embedded, result.deleted, len(embedder.embedded)) == (0, 0, mark)

    # Location: only the project record is embedded again.
    located = await client.patch(f"/api/v1/projects/{project_id}/location", headers=ana, json={"latitude": 14.5995, "longitude": 120.9842})
    assert located.status_code == 200, located.text
    assert embedder.texts_since(mark) == texts(store, project_id, "project")
    assert "site coordinates 14.5995, 120.984" in texts(store, project_id, "project")[0]

    # Delete: every record of the project is removed.
    assert (await client.delete(f"/api/v1/projects/{project_id}", headers=ana)).status_code == 200
    assert store.counts(project_id) == {}


async def test_progress_records_are_refreshed_when_older_than_today(client, people, project_id, model, embedder, store, session_factory) -> None:  # noqa: F811
    await save_activities(client, people, project_id)
    indexer = ProjectIndexer(store, embedder, session_factory, routes.load_project_progress)
    today = local_time.today()
    assert await indexer.refresh_progress(project_id, today) is False  # already of today
    tomorrow = today + timedelta(days=1)
    assert await indexer.refresh_progress(project_id, tomorrow) is True
    assert payloads(store, project_id, "project_progress")[0]["as_of"] == tomorrow.isoformat()


def saved_points(store, project) -> int:
    return sum(store.counts(project).values())


async def test_each_batch_is_saved_as_soon_as_it_is_embedded_with_a_pause_between_batches(client, people, project_id, model, embedder, store, session_factory, monkeypatch) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)  # 17 records
    monkeypatch.setattr(project_index, "EMBED_BATCH_SIZE", 2)
    pauses: list[tuple[float, int]] = []

    async def sleep(seconds):
        pauses.append((seconds, saved_points(store, project_id)))

    store.delete_project(project_id)
    indexer = ProjectIndexer(store, embedder, session_factory, routes.load_project_progress, batch_pause_seconds=60, sleep=sleep)
    mark = len(embedder.embedded)
    result = await indexer.sync_project(project_id)

    assert (result.records, result.embedded) == (17, 17) and saved_points(store, project_id) == 17
    assert [len(batch) for batch in embedder.embedded[mark:]] == [2, 2, 2, 2, 2, 2, 2, 2, 1]
    # A pause before each later batch (never before the first), each after the earlier batches were saved.
    assert pauses == [(60, n) for n in (2, 4, 6, 8, 10, 12, 14, 16)]

    # Changes that fit in one batch never pause.
    pauses.clear()
    await indexer.sync_project(project_id, full=True)  # 17 records: still 9 batches
    assert len(pauses) == 8
    pauses.clear()
    monkeypatch.setattr(project_index, "EMBED_BATCH_SIZE", 100)
    await indexer.sync_project(project_id, full=True)
    assert pauses == []

    # 0 switches the pause off.
    monkeypatch.setattr(project_index, "EMBED_BATCH_SIZE", 2)
    no_pause = ProjectIndexer(store, embedder, session_factory, routes.load_project_progress, batch_pause_seconds=0, sleep=sleep)
    await no_pause.sync_project(project_id, full=True)
    assert pauses == []


async def test_a_failed_batch_is_not_retried_and_the_next_sync_continues_from_the_saved_records(client, people, project_id, model, embedder, store, session_factory, monkeypatch) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    monkeypatch.setattr(project_index, "EMBED_BATCH_SIZE", 2)
    store.delete_project(project_id)

    async def no_sleep(seconds):
        return None

    refusing = QuotaEmbeddings(fail_on_call=3)
    indexer = ProjectIndexer(store, refusing, session_factory, routes.load_project_progress, batch_pause_seconds=60, sleep=no_sleep)
    with pytest.raises(ProjectSyncError) as raised:
        await indexer.sync_project(project_id)

    assert (raised.value.saved, raised.value.pending) == (4, 13)
    assert str(raised.value) == "4 records embedded and saved, 13 still to embed: 429 You exceeded your current quota"
    assert len(refusing.embedded) == 3  # the third batch failed once and was not sent again
    assert saved_points(store, project_id) == 4

    # The next sync embeds only the 13 records still missing (the saved ones match their hashes).
    again = ProjectIndexer(store, embedder, session_factory, routes.load_project_progress, batch_pause_seconds=60, sleep=no_sleep)
    mark = len(embedder.embedded)
    result = await again.sync_project(project_id)
    assert (result.records, result.embedded, result.deleted) == (17, 13, 0)
    assert sum(len(batch) for batch in embedder.embedded[mark:]) == 13 and saved_points(store, project_id) == 17
    assert (await again.sync_project(project_id)).embedded == 0


async def test_a_removed_record_is_deleted_even_when_embedding_fails(client, people, project_id, model, embedder, store, session_factory, monkeypatch) -> None:  # noqa: F811
    first, _ = await records_setup(client, people, project_id, model)
    assert store.counts(project_id)["line_match"] == 1
    juan = people["headers"]["juan"]
    link_id = next(line["link"]["id"] for line in (await client.get(links_url(project_id, first), headers=juan)).json()["lines"] if line["link"] and line["link"]["link_type"] == "activity")

    # The undo's background sync and the next sync both hit the quota: the line match goes anyway.
    refusing = QuotaEmbeddings(fail_on_call=1)
    app.dependency_overrides[routes.get_embedding_service] = lambda: refusing
    assert (await client.delete(links_url(project_id, first, link_id), headers=juan)).status_code == 200
    assert "line_match" not in store.counts(project_id)
    assert len(refusing.embedded) == 1  # the changed progress records: sent once, refused, not retried

    with pytest.raises(ProjectSyncError) as raised:
        await ProjectIndexer(store, QuotaEmbeddings(fail_on_call=1), session_factory, routes.load_project_progress).sync_project(project_id)
    assert raised.value.saved == 0 and raised.value.pending > 0  # the progress still waits for quota
    assert "line_match" not in store.counts(project_id) and store.counts(project_id)["activity"] == 2


# --- Access scope -----------------------------------------------------------------------------------


async def test_the_scope_follows_role_and_membership(client, people, project_id, model, embedder, store, session_factory) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    other = await create_project(client, people["headers"]["ana"], "PRJ-OTHER")  # no members
    await save_activities(client, people, other)
    assert store.counts(other)["activity"] == 2

    pedro = await scope_of(session_factory, "pedro")  # member contractor
    assert pedro.project_ids == frozenset({project_id}) and not pedro.record_types & set(LOGBOOK_RECORD_TYPES)
    rosa = await scope_of(session_factory, "rosa")  # site engineer, not a member
    maria = await scope_of(session_factory, "maria")  # admin
    ana = await scope_of(session_factory, "ana")  # manager: every project
    assert (rosa.project_ids, maria, ana.project_ids) == (frozenset(), RecordScope.nothing(), None)

    day = date(2026, 1, 10)
    contractor = retriever_for(store, embedder, pedro)
    for documents in (await contractor.for_daily_memorandum(project_id, day), await contractor.for_catch_up_plan(project_id)):
        assert documents and not {d.metadata["record_type"] for d in documents} & set(LOGBOOK_RECORD_TYPES)
    assert await contractor.for_daily_memorandum(other, day) == [] and await contractor.for_catch_up_plan(other) == []
    for memo_type in ("manpower", "equipment", "weather", "safety", "incident", "materials", "quality"):
        assert await contractor.for_memo(memo_type, project_id, day) == []  # a contractor sees no logbook records
    assert {d.metadata["project_code"] for d in contractor.invoke("Excavation for footings")} == {"PRJ-LOG"}

    queries = len(embedder.queries)
    for scope in (rosa, maria):
        nobody = retriever_for(store, embedder, scope)
        assert await nobody.for_daily_memorandum(project_id, day) == [] and await nobody.for_catch_up_plan(project_id) == []
        assert nobody.invoke("Excavation for footings") == []
    assert len(embedder.queries) == queries  # an empty scope never searches (nothing embedded either)

    manager = retriever_for(store, embedder, ana)
    assert {d.metadata["project_code"] for d in manager.invoke("Excavation for footings")} == {"PRJ-LOG", "PRJ-OTHER"}


async def test_the_memo_types_get_their_records_by_exact_filters(client, people, project_id, model, embedder, store, session_factory) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    manager = retriever_for(store, embedder, await scope_of(session_factory, "ana"))
    reranker = manager.rerank_service
    queries, day = len(embedder.queries), date(2026, 1, 10)
    expected = {
        "manpower": "logbook_manpower", "equipment": "logbook_equipment", "weather": "logbook_weather",
        "safety": "logbook_concerns", "incident": "logbook_concerns",
    }
    for memo_type, section in expected.items():
        documents = await manager.for_memo(memo_type, project_id, day)
        assert [d.metadata["record_type"] for d in documents] == ["logbook", section]  # the header, then the section
        assert {d.metadata["date"] for d in documents} == {"2026-01-10"} and {d.metadata["retrieval"] for d in documents} == {REQUIRED}
    for memo_type in ("materials", "quality"):  # the header only: the notes are the facts
        assert [d.metadata["record_type"] for d in await manager.for_memo(memo_type, project_id, day)] == ["logbook"]
    for memo_type in (*expected, "materials"):  # a date with no verified logbook has no records at all
        assert await manager.for_memo(memo_type, project_id, date(2026, 1, 13)) == []
        assert await manager.for_memo(memo_type, project_id, date(2026, 1, 11)) == []
    assert len(embedder.queries) == queries and not reranker.calls  # exact filters: no embedding search, no rerank


async def test_the_scope_filter_is_inside_every_qdrant_query(client, people, project_id, model, embedder, store, session_factory) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    calls = []
    real_scroll, real_query = store.client.scroll, store.client.query_points

    def scroll(**kwargs):
        calls.append(kwargs["scroll_filter"])
        return real_scroll(**kwargs)

    def query_points(**kwargs):
        calls.append(kwargs["query_filter"])
        return real_query(**kwargs)

    store.client.scroll, store.client.query_points = scroll, query_points
    retriever = retriever_for(store, embedder, await scope_of(session_factory, "pedro"))
    await retriever.for_daily_memorandum(project_id, date(2026, 1, 10))
    await retriever.for_catch_up_plan(project_id)
    retriever.invoke("Excavation for footings")
    assert calls
    for query_filter in calls:
        conditions = {condition.key: condition.match.any for condition in query_filter.must if getattr(condition.match, "any", None)}
        assert conditions["project_id"] == [project_id]
        assert "logbook" not in conditions["record_type"] and "line_match" not in conditions["record_type"]


# --- The two retrievals ----------------------------------------------------------------------------


async def test_the_daily_memorandum_gets_that_days_records_progress_and_the_next_7_days(client, people, project_id, model, embedder, store, session_factory) -> None:  # noqa: F811
    first, _ = await records_setup(client, people, project_id, model)
    retriever = retriever_for(store, embedder, await scope_of(session_factory, "juan"))
    documents = await retriever.for_daily_memorandum(project_id, date(2026, 1, 10))
    required = [(d.metadata["record_type"], d.metadata["date"], d.metadata["activity_code"]) for d in documents if d.metadata["retrieval"] == REQUIRED]
    today = local_time.today().isoformat()
    assert required == [
        ("project_progress", today, None),
        ("logbook", "2026-01-10", None),
        ("line_match", "2026-01-10", "A1"),
        ("activity_progress", today, "A1"),  # worked on that day, and behind
        ("activity_progress", today, "B2"),  # behind
        ("activity", "2026-01-05", "A1"),  # planned in 01-11..01-17
        ("activity", "2026-01-15", "B2"),
    ]
    logbook = next(d for d in documents if d.metadata["record_type"] == "logbook")
    assert (logbook.metadata["source_id"], logbook.metadata["project_code"]) == (first, "PRJ-LOG")
    # Similar: past approved logbook work only, up to that date (the 01-12 logbook is later).
    similar = [d for d in documents if d.metadata["retrieval"] == SIMILAR]
    assert all(d.metadata["record_type"] in ("logbook", "line_match") and d.metadata["date"] <= "2026-01-10" for d in similar)
    assert {d.metadata["point_id"] for d in similar}.isdisjoint({d.metadata["point_id"] for d in documents if d.metadata["retrieval"] == REQUIRED})
    # A day without a logbook: no logbook records, the rest as before.
    other_day = await retriever.for_daily_memorandum(project_id, date(2026, 1, 20))
    assert not [d for d in other_day if d.metadata["record_type"] in ("logbook", "line_match") and d.metadata["retrieval"] == REQUIRED]
    assert [d.metadata["activity_code"] for d in other_day if d.metadata["record_type"] == "activity"] == []  # nothing planned after 01-19


async def test_the_catch_up_plan_gets_behind_activities_recent_work_and_successors(client, people, project_id, model, embedder, store, session_factory) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    reranker = SpyReranker()
    retriever = retriever_for(store, embedder, await scope_of(session_factory, "juan"), reranker)
    documents = await retriever.for_catch_up_plan(project_id)
    required = [d for d in documents if d.metadata["retrieval"] == REQUIRED]
    assert [(d.metadata["record_type"], d.metadata["activity_code"]) for d in required] == [
        ("project_progress", None),
        ("line_match", "A1"),  # the latest approved work on A1
        ("activity_progress", "A1"),
        ("activity_progress", "B2"),
        ("activity", "A1"),
        ("activity", "B2"),
    ]
    progress = next(d for d in required if d.metadata["record_type"] == "activity_progress" and d.metadata["activity_code"] == "A1")
    assert "Remaining (estimated from the actual %): 9 of 10 work days." in progress.page_content
    # Similar: through invoke (embedding + filtered search + rerank), logbook records not already required.
    similar = [d for d in documents if d.metadata["retrieval"] == SIMILAR]
    assert similar and all(d.metadata["record_type"] in ("logbook", "line_match") and d.metadata["for_activity"] in ("A1", "B2") for d in similar)
    assert reranker.calls and all(top_n == SIMILAR_PER_ACTIVITY for _, _, top_n in reranker.calls)
    # Both are late critical-path activities: the larger slippage first (B2 -100, A1 -90 points).
    assert embedder.queries[:2] == ["B2 Pouring of footing concrete", "A1 Excavation for footings"]


async def test_successors_are_the_activities_that_depend_on_a_behind_one(client, people, project_id, model, embedder, store, session_factory) -> None:  # noqa: F811
    # A1 runs 400 days from 2026-01-05, so only A1 is under way (and behind: 10% on the SWA);
    # B2 (after A1) and C3 (after B2) are not due yet.
    activities = [
        {"code": "A1", "description": "Excavation for footings", "duration_days": 400},
        {"code": "B2", "description": "Pouring of footing concrete", "duration_days": 5, "predecessors": ["A1"]},
        {"code": "C3", "description": "Backfilling", "duration_days": 3, "predecessors": ["B2"]},
    ]
    await save_activities(client, people, project_id, activities)
    model.matching.answer = proposals(("L1", "A1", 0.9))
    logbook = (await logbook_with_lines(client, people, project_id, model, "2026-01-16", ["A1 excavation"]))["id"]
    await link(client, people["headers"]["juan"], project_id, logbook, 0, link_type="activity", activity_code="A1")
    await save_swa(client, people, project_id, "2026-01-16")
    retriever = retriever_for(store, embedder, RecordScope.for_user("manager", []))
    documents = await retriever.for_catch_up_plan(project_id)
    assert [d.metadata["activity_code"] for d in documents if d.metadata["record_type"] == "activity_progress"] == ["A1"]
    # B2 depends on A1: a successor. C3 depends on B2 only: not listed.
    successors = [d for d in documents if d.metadata.get("successor_of")]
    assert [(d.metadata["activity_code"], d.metadata["successor_of"], d.metadata["retrieval"]) for d in successors] == [("B2", ["A1"], REQUIRED)]
    assert "C3" not in {d.metadata.get("activity_code") for d in documents}


# --- The similar part's limits ------------------------------------------------------------------------


class FakeStore:
    """Every search returns 5 new candidates; records each filter."""

    def __init__(self) -> None:
        self.filters: list[Filter] = []

    def search(self, vector, query_filter, limit):
        self.filters.append(query_filter)
        start = len(self.filters) * 100
        return [SimpleNamespace(id=str(uuid.uuid4()), payload={"text": f"line {start + i}", "record_type": "line_match", "project_code": "X"}) for i in range(5)]


def behind_documents(count: int) -> list:
    from langchain_core.documents import Document

    return [
        Document(page_content="", metadata={"activity_code": f"C{i}", "description": f"work {i}", "late_critical": i == 5, "slippage": -10.0 - i, "point_id": f"p{i}"})
        for i in range(count)
    ]


async def test_the_similar_part_keeps_3_per_activity_and_10_in_total_within_the_scope() -> None:
    store, reranker, embeddings = FakeStore(), SpyReranker(), CountingEmbeddings()
    scope = RecordScope(frozenset({"p-1", "p-2"}), frozenset(RECORD_TYPES))
    retriever = ProjectRecordRetriever(store=store, embedding_service=embeddings, rerank_service=reranker, scope=scope)
    found = await retriever._similar(behind_documents(8), set())
    assert len(found) == MAX_SIMILAR == 10
    assert [d.metadata["for_activity"] for d in found] == ["C5"] * 3 + ["C7"] * 3 + ["C6"] * 3 + ["C4"]  # late critical, then most slippage
    assert len(store.filters) == 4 and [top_n for _, _, top_n in reranker.calls] == [3, 3, 3, 3]
    for query_filter in store.filters:
        conditions = {condition.key: condition.match.any for condition in query_filter.must}
        assert conditions == {"record_type": ["line_match", "logbook"], "project_id": ["p-1", "p-2"]}
    # A contractor's scope has no logbook records: nothing is searched or embedded.
    contractor = ProjectRecordRetriever(
        store=FakeStore(), embedding_service=CountingEmbeddings(), rerank_service=SpyReranker(),
        scope=RecordScope.for_user("contractor", ["p-1"]),
    )
    assert await contractor._similar(behind_documents(3), set()) == []
    assert contractor.store.filters == [] and contractor.embedding_service.queries == []


class FailingReranker:
    def __init__(self, fail_from: int) -> None:
        self.calls, self.fail_from = 0, fail_from

    def rerank(self, query, documents, top_n=5):
        self.calls += 1
        if self.calls >= self.fail_from:
            raise RuntimeError("429 Too Many Requests")
        return [{"index": index, "score": 1.0} for index in range(min(top_n, len(documents)))]


async def test_a_failing_similar_search_stops_the_similar_part_only(client, people, project_id, model, embedder, store, session_factory) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    scope = await scope_of(session_factory, "juan")
    reference = await retriever_for(store, embedder, scope).for_catch_up_plan(project_id)
    assert [d for d in reference if d.metadata["retrieval"] == SIMILAR]  # with Cohere working, similar records are found
    reranker = FailingReranker(fail_from=1)  # Cohere refuses at once
    documents = await retriever_for(store, embedder, scope, reranker).for_catch_up_plan(project_id)
    required = [d.metadata["point_id"] for d in documents if d.metadata["retrieval"] == REQUIRED]
    assert required == [d.metadata["point_id"] for d in reference if d.metadata["retrieval"] == REQUIRED]
    assert reranker.calls == 1 and not [d for d in documents if d.metadata["retrieval"] == SIMILAR]


# --- Commands ---------------------------------------------------------------------------------------


async def test_the_rebuild_command_syncs_every_project_and_removes_deleted_ones(client, people, project_id, model, embedder, store, session_factory) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    orphan = str(uuid.uuid4())
    store.upsert([ProjectRecord(point_id(orphan, "project", "project"), "project", "gone", {"project_id": orphan, "record_type": "project"})], embedder.embed_texts(["gone"]))
    indexer = ProjectIndexer(store, embedder, session_factory, routes.load_project_progress)
    out: list[str] = []
    assert await reindex_projects.run(argparse.Namespace(project=None, full=False), session_factory=session_factory, indexer=indexer, out=out.append) == 0
    assert out[0] == (
        "PRJ-LOG: 17 records (project 1, activity 2, logbook 2, logbook_manpower 2, logbook_equipment 2, logbook_weather 2, logbook_concerns 2, line_match 1, project_progress 1, activity_progress 2); 0 embedded, 0 removed"
    )
    assert out[-1] == "Removed the records of 1 projects that no longer exist." and store.counts(orphan) == {}

    out.clear()
    assert await reindex_projects.run(argparse.Namespace(project="PRJ-LOG", full=True), session_factory=session_factory, indexer=indexer, out=out.append) == 0
    assert out == ["PRJ-LOG: 17 records (project 1, activity 2, logbook 2, logbook_manpower 2, logbook_equipment 2, logbook_weather 2, logbook_concerns 2, line_match 1, project_progress 1, activity_progress 2); 17 embedded, 0 removed"]
    assert await reindex_projects.run(argparse.Namespace(project="NOPE", full=False), session_factory=session_factory, indexer=indexer, out=out.append) == 2


async def test_the_rebuild_command_reports_a_failed_batch_and_continues_when_run_again(client, people, project_id, model, embedder, store, session_factory, monkeypatch) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    monkeypatch.setattr(project_index, "EMBED_BATCH_SIZE", 2)
    store.delete_project(project_id)

    async def no_sleep(seconds):
        return None

    args = argparse.Namespace(project="PRJ-LOG", full=False)
    refusing = ProjectIndexer(store, QuotaEmbeddings(fail_on_call=2), session_factory, routes.load_project_progress, sleep=no_sleep)
    out: list[str] = []
    assert await reindex_projects.run(args, session_factory=session_factory, indexer=refusing, out=out.append) == 1
    assert out == ["PRJ-LOG: stopped, 2 records embedded and saved, 15 still to embed: 429 You exceeded your current quota. Run the command again to continue."]

    out.clear()
    indexer = ProjectIndexer(store, embedder, session_factory, routes.load_project_progress, sleep=no_sleep)
    assert await reindex_projects.run(args, session_factory=session_factory, indexer=indexer, out=out.append) == 0
    assert out == ["PRJ-LOG: 17 records (project 1, activity 2, logbook 2, logbook_manpower 2, logbook_equipment 2, logbook_weather 2, logbook_concerns 2, line_match 1, project_progress 1, activity_progress 2); 15 embedded, 0 removed"]


async def test_the_retrieval_report_prints_both_groups_for_both_functions(client, people, project_id, model, embedder, store, session_factory) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)

    def make(scope):
        return retriever_for(store, embedder, scope)

    out: list[str] = []
    args = argparse.Namespace(project="PRJ-LOG", date="2026-01-10", username=None)
    assert await retrieval_report.run(args, session_factory=session_factory, make_retriever=make, out=out.append) == 0
    text = "\n".join(out)
    assert out[0] == "Project PRJ-LOG, scope of a manager."
    assert "\nDaily Memorandum of 2026-01-10" in text and "\nCatch-up Plan" in text
    assert text.count("Required (exact filters): ") == 2 and text.count("Similar (embedding search + rerank): ") == 2
    assert "  [line_match] 2026-01-10 A1\n      On 2026-01-10 (verified Daily Logbook" in text

    out.clear()
    args = argparse.Namespace(project="PRJ-LOG", date=None, username="pedro")  # the latest verified logbook: 01-12
    assert await retrieval_report.run(args, session_factory=session_factory, make_retriever=make, out=out.append) == 0
    text = "\n".join(out)
    assert out[0] == "Project PRJ-LOG, scope of pedro (contractor)." and "Daily Memorandum of 2026-01-12" in text
    assert "[logbook]" not in text and "[line_match]" not in text
    assert await retrieval_report.run(argparse.Namespace(project="NOPE", date=None, username=None), session_factory=session_factory, make_retriever=make, out=out.append) == 2
