"""The project knowledge index (Stage 3): the project records (services/project_records.py) in
their own Qdrant collection (QDRANT_PROJECT_COLLECTION), never mixed with the personal documents.

ProjectIndexer.sync_project() is the one way records are written: it builds every record of the
project from the database, compares them with the index by point ID and text hash, embeds and
writes only the new or changed ones, and deletes the ones that no longer exist (all of them when
the project was deleted). The routes run it in the background after a change (schedule import,
logbook verified, line approved/changed/rejected/undone, location changed, project created or
deleted); `python -m rag_backend.reindex_projects` runs it for every project.

Progress records depend on the date (the planned % moves every day): refresh_progress() syncs a
project again when its progress records are of an earlier date than today (Manila).

Records are embedded in batches of EMBED_BATCH_SIZE and each batch is written as soon as it is
embedded, with a pause between batches (PROJECT_INDEX_BATCH_PAUSE_SECONDS; the Gemini free tier
allows 100 embedded texts per minute). A failed batch is not retried: the batches already written
stay, and the next sync embeds only what is still missing (their hashes match). Records that no
longer exist are deleted before anything is embedded, so a removal never waits for quota.
"""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from qdrant_client import QdrantClient
from qdrant_client.http.models import (
    Distance,
    FieldCondition,
    Filter,
    FilterSelector,
    MatchValue,
    PayloadSchemaType,
    PointIdsList,
    PointStruct,
    VectorParams,
)
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from rag_backend.database.models import Project
from rag_backend.database.repositories import DailyLogbookRepository, LogbookLineLinkRepository, ProjectActivityRepository
from rag_backend.services import local_time
from rag_backend.services.errors import VectorStoreConfigError
from rag_backend.services.progress import ProjectProgress
from rag_backend.services.project_records import PROJECT_PROGRESS, ProjectRecord, build_records, point_id

logger = logging.getLogger(__name__)

# Payload fields the retriever filters on, with their index type.
INDEXED_FIELDS: dict[str, PayloadSchemaType] = {
    "project_id": PayloadSchemaType.KEYWORD,
    "record_type": PayloadSchemaType.KEYWORD,
    "activity_code": PayloadSchemaType.KEYWORD,
    "predecessors": PayloadSchemaType.KEYWORD,
    "day": PayloadSchemaType.INTEGER,
    "finish_day": PayloadSchemaType.INTEGER,
    "behind": PayloadSchemaType.BOOL,
    "late_critical": PayloadSchemaType.BOOL,
}
_SCROLL_PAGE = 256
EMBED_BATCH_SIZE = 100

# (project, session, as_of) -> (progress, verified logbooks, latest verified date): routes.load_project_progress.
ProgressLoader = Callable[[Project, AsyncSession, date], Awaitable[tuple[ProjectProgress | None, int, date | None]]]


def project_filter(project_id: uuid.UUID | str, *conditions: FieldCondition) -> Filter:
    return Filter(must=[FieldCondition(key="project_id", match=MatchValue(value=str(project_id))), *conditions])


class ProjectRecordStore:
    """The project records collection in Qdrant (synchronous; called through asyncio.to_thread)."""

    def __init__(self, client: QdrantClient, collection_name: str) -> None:
        self.client = client
        self.collection_name = collection_name

    def exists(self) -> bool:
        return self.client.collection_exists(self.collection_name)

    def ensure_collection(self, vector_size: int) -> None:
        if not self.client.collection_exists(self.collection_name):
            self.client.create_collection(
                collection_name=self.collection_name, vectors_config=VectorParams(size=vector_size, distance=Distance.COSINE)
            )
            logger.info("Created Qdrant collection: %s", self.collection_name)
        info = self.client.get_collection(self.collection_name)
        size = getattr(info.config.params.vectors, "size", None)
        if size != vector_size:
            raise VectorStoreConfigError(
                f"Qdrant collection '{self.collection_name}' stores vectors of size {size}, but the embedding model produces "
                f"size {vector_size}. Use a new QDRANT_PROJECT_COLLECTION name or rebuild the index."
            )
        existing = set((info.payload_schema or {}).keys())
        for name, schema in INDEXED_FIELDS.items():
            if name not in existing:
                self.client.create_payload_index(collection_name=self.collection_name, field_name=name, field_schema=schema)

    def scroll(self, query_filter: Filter | None, *, with_vectors: bool = False, payload: Any = True) -> list[Any]:
        """Every point matching the filter (in pages)."""
        if not self.exists():
            return []
        points, offset = [], None
        while True:
            page, offset = self.client.scroll(
                collection_name=self.collection_name, scroll_filter=query_filter, limit=_SCROLL_PAGE, offset=offset,
                with_payload=payload, with_vectors=with_vectors,
            )
            points += page
            if offset is None:
                return points

    def search(self, vector: list[float], query_filter: Filter, limit: int) -> list[Any]:
        if not self.exists():
            return []
        return self.client.query_points(
            collection_name=self.collection_name, query=vector, query_filter=query_filter, limit=limit, with_payload=True, with_vectors=False,
        ).points

    def hashes(self, project_id: uuid.UUID | str) -> dict[str, str]:
        """point ID -> text hash of the project's records in the index."""
        return {str(point.id): (point.payload or {}).get("text_hash", "") for point in self.scroll(project_filter(project_id), payload=["text_hash"])}

    def upsert(self, records: list[ProjectRecord], vectors: list[list[float]]) -> None:
        self.ensure_collection(len(vectors[0]))
        points = [PointStruct(id=record.point_id, vector=vector, payload=record.payload()) for record, vector in zip(records, vectors, strict=True)]
        self.client.upsert(collection_name=self.collection_name, points=points)

    def delete(self, point_ids: list[str]) -> None:
        if point_ids and self.exists():
            self.client.delete(collection_name=self.collection_name, points_selector=PointIdsList(points=point_ids))

    def delete_project(self, project_id: uuid.UUID | str) -> None:
        if self.exists():
            self.client.delete(collection_name=self.collection_name, points_selector=FilterSelector(filter=project_filter(project_id)))

    def progress_as_of(self, project_id: uuid.UUID | str) -> str | None:
        """The date (YYYY-MM-DD) of the project's progress records in the index, None without any."""
        if not self.exists():
            return None
        points = self.client.retrieve(self.collection_name, [point_id(project_id, PROJECT_PROGRESS, "project")], with_payload=["as_of"])
        return (points[0].payload or {}).get("as_of") if points else None

    def counts(self, project_id: uuid.UUID | str) -> dict[str, int]:
        """How many records of each type the project has in the index."""
        counted: dict[str, int] = {}
        for point in self.scroll(project_filter(project_id), payload=["record_type"]):
            record_type = (point.payload or {}).get("record_type", "?")
            counted[record_type] = counted.get(record_type, 0) + 1
        return counted

    def project_ids(self) -> set[str]:
        return {str((point.payload or {}).get("project_id")) for point in self.scroll(None, payload=["project_id"])}


@dataclass(frozen=True)
class SyncResult:
    project_id: str
    records: int  # records the project has now
    embedded: int  # new or changed records embedded and written
    deleted: int  # records removed from the index


class ProjectSyncError(RuntimeError):
    """A sync stopped at a failed batch (for example 429 quota exceeded). The `saved` records were
    embedded and written before it; the next sync embeds the `pending` ones."""

    def __init__(self, project_id: uuid.UUID, saved: int, pending: int, error: Exception) -> None:
        super().__init__(f"{saved} records embedded and saved, {pending} still to embed: {error}")
        self.project_id = project_id
        self.saved = saved
        self.pending = pending


class ProjectIndexer:
    """Keeps the index equal to the database, one project at a time (one sync per project at a time)."""

    # One lock per project (and event loop: a lock belongs to the loop it was first used in).
    _locks: dict[tuple[int, str], asyncio.Lock] = {}

    def __init__(
        self,
        store: ProjectRecordStore,
        embedding_service,
        session_factory: async_sessionmaker[AsyncSession],
        progress_loader: ProgressLoader,
        *,
        batch_pause_seconds: float = 0,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.store = store
        self.embedding_service = embedding_service
        self.session_factory = session_factory
        self.progress_loader = progress_loader
        self.batch_pause_seconds = batch_pause_seconds
        self.sleep = sleep

    async def _records(self, project_id: uuid.UUID, today: date) -> list[ProjectRecord] | None:
        """The project's records built from the database; None when the project no longer exists."""
        async with self.session_factory() as db_session:
            project = await db_session.get(Project, project_id)
            if project is None:
                return None
            activities = await ProjectActivityRepository(db_session).list_for_project(project.id)
            logbooks = [logbook for logbook, _ in await DailyLogbookRepository(db_session).list_for_project(project.id)]
            links = await LogbookLineLinkRepository(db_session).list_activity_links(project.id)
            progress, verified, latest = await self.progress_loader(project, db_session, today) if activities else (None, 0, None)
            return build_records(project, activities, logbooks, links, progress, verified_logbooks=verified, last_verified=latest)

    async def sync_project(self, project_id: uuid.UUID | str, *, today: date | None = None, full: bool = False) -> SyncResult:
        """Make the project's records in the index equal to the database. Only new or changed
        records are embedded (all of them with full=True)."""
        project_id = uuid.UUID(str(project_id))
        lock = self._locks.setdefault((id(asyncio.get_running_loop()), str(project_id)), asyncio.Lock())
        async with lock:
            records = await self._records(project_id, today or local_time.today())
            if records is None:
                await asyncio.to_thread(self.store.delete_project, project_id)
                logger.info("Project records of deleted project %s removed from the index", project_id)
                return SyncResult(str(project_id), 0, 0, -1)
            existing = await asyncio.to_thread(self.store.hashes, project_id)
            changed = [record for record in records if full or existing.get(record.point_id) != record.text_hash]
            stale = sorted(set(existing) - {record.point_id for record in records})
            # Removals first: they need no embedding, so a failed batch (quota) never keeps a record
            # that no longer exists (for example an undone line match).
            await asyncio.to_thread(self.store.delete, stale)
            await self._embed_and_save(project_id, changed)
            logger.info(
                "Project records of %s synced: %d records, %d embedded, %d removed", project_id, len(records), len(changed), len(stale)
            )
            return SyncResult(str(project_id), len(records), len(changed), len(stale))

    async def _embed_and_save(self, project_id: uuid.UUID, records: list[ProjectRecord]) -> None:
        """Embed and write the records batch by batch, pausing between batches. No retry."""
        for start in range(0, len(records), EMBED_BATCH_SIZE):
            if start and self.batch_pause_seconds > 0:
                logger.info("Project records of %s: %d of %d saved, next batch in %g s", project_id, start, len(records), self.batch_pause_seconds)
                await self.sleep(self.batch_pause_seconds)
            batch = records[start:start + EMBED_BATCH_SIZE]
            try:
                vectors = await asyncio.to_thread(self.embedding_service.embed_texts, [record.text for record in batch])
                await asyncio.to_thread(self.store.upsert, batch, vectors)
            except Exception as error:
                raise ProjectSyncError(project_id, start, len(records) - start, error) from error

    async def sync_quietly(self, project_id: uuid.UUID | str) -> None:
        """For background tasks: a failure is logged and never reaches the user (the next change
        or `reindex_projects` brings the index up to date)."""
        try:
            await self.sync_project(project_id)
        except Exception as error:
            logger.warning("Project records of %s could not be synced: %s", project_id, error)

    async def refresh_progress(self, project_id: uuid.UUID | str, today: date | None = None) -> bool:
        """Sync the project again when its progress records are of an earlier date than today
        (the planned % moves every day). True when it was synced."""
        today = today or local_time.today()
        as_of = await asyncio.to_thread(self.store.progress_as_of, project_id)
        if as_of is not None and as_of >= today.isoformat():
            return False
        await self.sync_project(project_id, today=today)
        return True
