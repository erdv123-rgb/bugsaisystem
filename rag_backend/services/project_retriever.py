"""The LangChain retriever over the project records (Stage 3), for the two memoranda the
Decision Support System generates in Stage 4: the Daily Memorandum and the Catch-up Plan.

The access scope is fixed when the retriever is made (RecordScope.for_user) and is part of every
Qdrant call (the filter is inside the search, never applied afterwards):
- site engineer: the projects they are a member of, every record type
- contractor: the projects they are a member of, without logbook and line_match records (they
  see no logbooks anywhere in the app)
- manager: every project (managers open every project), every record type
- admin and pending: nothing; an empty scope never searches

Two fixed functions return LangChain Documents marked metadata["retrieval"]:
- "required": selected with exact metadata filters, so nothing a memorandum needs is missed
- "similar": for each behind or late-critical activity, the most similar past approved
  line_match / logbook records of the projects in scope, found with invoke() (Gemini embedding,
  Qdrant search with the scope filter, Cohere rerank): SIMILAR_PER_ACTIVITY per activity, at
  most MAX_SIMILAR in total, querying at most MAX_SIMILAR_QUERIES activities.
Every Document carries project_code, record_type, date, activity_code and source_id, so Stage 4
can cite the records it used.
"""

import asyncio
import logging
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from pydantic import ConfigDict
from qdrant_client.http.models import FieldCondition, Filter, MatchAny, MatchValue, Range
from sqlalchemy.ext.asyncio import AsyncSession

from rag_backend.database.models import User
from rag_backend.database.repositories import ProjectRepository
from rag_backend.services.project_records import (
    ACTIVITY,
    ACTIVITY_PROGRESS,
    LINE_MATCH,
    LOGBOOK,
    LOGBOOK_CONCERNS,
    LOGBOOK_EQUIPMENT,
    LOGBOOK_MANPOWER,
    LOGBOOK_RECORD_TYPES,
    LOGBOOK_WEATHER,
    PROJECT,
    PROJECT_PROGRESS,
    RECORD_TYPES,
)
from rag_backend.services.roles import (
    CONTRACTOR,
    EQUIPMENT_REPORT,
    INCIDENT_MEMO,
    MANAGER,
    MANPOWER_REPORT,
    MATERIALS_MEMO,
    QUALITY_MEMO,
    SAFETY_MEMO,
    SITE_ENGINEER,
    WEATHER_REPORT,
)

logger = logging.getLogger(__name__)

REQUIRED = "required"
SIMILAR = "similar"
SIMILAR_RECORD_TYPES: tuple[str, ...] = (LINE_MATCH, LOGBOOK)
SIMILAR_PER_ACTIVITY = 3
MAX_SIMILAR = 10
MAX_SIMILAR_QUERIES = 10
# Activities planned in the days after the memorandum's date.
MEMORANDUM_DAYS_AHEAD = 7
# The latest approved logbook lines of each behind activity in the Catch-up Plan.
RECENT_WORK_PER_ACTIVITY = 5

_TYPE_ORDER = {record_type: index for index, record_type in enumerate((PROJECT, PROJECT_PROGRESS, LOGBOOK, LOGBOOK_MANPOWER, LOGBOOK_EQUIPMENT, LOGBOOK_WEATHER, LOGBOOK_CONCERNS, LINE_MATCH, ACTIVITY_PROGRESS, ACTIVITY))}


@dataclass(frozen=True)
class RecordScope:
    """Which records a user may get: project IDs (None: every project) and record types."""

    project_ids: frozenset[str] | None
    record_types: frozenset[str]

    @classmethod
    def nothing(cls) -> "RecordScope":
        return cls(frozenset(), frozenset())

    @classmethod
    def for_user(cls, role: str, member_project_ids: Iterable[uuid.UUID | str]) -> "RecordScope":
        members = frozenset(str(project_id) for project_id in member_project_ids)
        if role == MANAGER:
            return cls(None, frozenset(RECORD_TYPES))
        if role == SITE_ENGINEER:
            return cls(members, frozenset(RECORD_TYPES))
        if role == CONTRACTOR:
            return cls(members, frozenset(RECORD_TYPES) - set(LOGBOOK_RECORD_TYPES))
        return cls.nothing()  # admin, pending: no project data

    def allows_project(self, project_id: uuid.UUID | str) -> bool:
        return bool(self.record_types) and (self.project_ids is None or str(project_id) in self.project_ids)

    def query_filter(
        self, project_ids: Iterable[str] | None = None, record_types: Iterable[str] | None = None, conditions: Iterable[FieldCondition] = (),
        should: Iterable[FieldCondition] = (),
    ) -> Filter | None:
        """The Qdrant filter: this scope narrowed to these projects and types, with more
        conditions. None when nothing is allowed (then nothing is searched)."""
        projects = self.project_ids
        if project_ids is not None:
            wanted = {str(project_id) for project_id in project_ids}
            projects = frozenset(wanted) if projects is None else projects & wanted
        types = self.record_types & set(record_types) if record_types is not None else self.record_types
        if (projects is not None and not projects) or not types:
            return None
        must = [FieldCondition(key="record_type", match=MatchAny(any=sorted(types)))]
        if projects is not None:
            must.append(FieldCondition(key="project_id", match=MatchAny(any=sorted(projects))))
        should = list(should)
        return Filter(must=[*must, *conditions], should=should or None)


async def scope_for_account(user: User, db_session: AsyncSession) -> RecordScope:
    """The scope of a user account: its role and the projects it is a member of."""
    members = [project.id for project in await ProjectRepository(db_session).list_projects_for_user(user.id)]
    return RecordScope.for_user(user.role, members)


def _document(point: Any, retrieval: str, **extra) -> Document:
    payload = dict(point.payload or {})
    text = payload.pop("text", "")
    payload.pop("text_hash", None)
    return Document(page_content=text, metadata={**payload, "point_id": str(point.id), "retrieval": retrieval, **extra})


def _order(documents: Iterable[Document]) -> list[Document]:
    return sorted(
        documents,
        key=lambda d: (
            _TYPE_ORDER.get(d.metadata.get("record_type"), 99), d.metadata.get("day") or 0, d.metadata.get("sort") or 0,
            d.metadata.get("activity_code") or "",
        ),
    )


def _unique(documents: Iterable[Document], seen: set[str] | None = None) -> list[Document]:
    seen = set() if seen is None else seen
    kept = []
    for document in documents:
        if document.metadata["point_id"] not in seen:
            seen.add(document.metadata["point_id"])
            kept.append(document)
    return kept


def _behind_first(documents: list[Document]) -> list[Document]:
    """Late critical-path activities first, then the largest slippage."""
    return sorted(documents, key=lambda d: (not d.metadata.get("late_critical"), d.metadata.get("slippage") or 0.0))


class ProjectRecordRetriever(BaseRetriever):
    """Similarity search over the project records within the scope (invoke), and the two fixed
    retrievals for the Daily Memorandum and the Catch-up Plan."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    store: Any  # ProjectRecordStore
    embedding_service: Any  # embed_query(text) -> vector (Gemini)
    rerank_service: Any  # rerank(query, texts, top_n) -> [{"index", "score"}] (Cohere)
    scope: RecordScope
    indexer: Any = None  # ProjectIndexer: progress records are refreshed before the fixed retrievals
    search_k: int = 20
    top_n: int = 8

    def _get_relevant_documents(
        self,
        query: str,
        *,
        run_manager: CallbackManagerForRetrieverRun,
        project_ids: Iterable[str] | None = None,
        record_types: Iterable[str] | None = None,
        top_n: int | None = None,
        exclude_ids: Iterable[str] = (),
        before_day: date | None = None,
    ) -> list[Document]:
        """Gemini embedding of the query, Qdrant search with the scope filter, Cohere rerank."""
        conditions = [FieldCondition(key="day", range=Range(lte=before_day.toordinal()))] if before_day else []
        query_filter = self.scope.query_filter(project_ids, record_types, conditions)
        if query_filter is None:
            return []
        excluded = set(exclude_ids)
        vector = self.embedding_service.embed_query(query)
        points = [point for point in self.store.search(vector, query_filter, self.search_k) if str(point.id) not in excluded]
        if not points:
            return []
        ranked = self.rerank_service.rerank(query, [(point.payload or {}).get("text", "") for point in points], top_n or self.top_n)
        return [
            _document(points[item["index"]], SIMILAR, score=item.get("score"))
            for item in ranked
            if 0 <= item["index"] < len(points)
        ]

    # --- Exact selection ----------------------------------------------------------------------

    def _fetch(self, project_id: str, record_types: Iterable[str], *conditions: FieldCondition, should: Iterable[FieldCondition] = ()) -> list[Document]:
        query_filter = self.scope.query_filter([project_id], record_types, conditions, should)
        if query_filter is None:
            return []
        return [_document(point, REQUIRED) for point in self.store.scroll(query_filter)]

    async def _fetch_async(self, project_id: str, record_types: Iterable[str], *conditions: FieldCondition, should: Iterable[FieldCondition] = ()) -> list[Document]:
        return await asyncio.to_thread(self._fetch, project_id, list(record_types), *conditions, should=list(should))

    async def _refresh(self, project_id: str) -> None:
        if self.indexer is None:
            return
        try:
            await self.indexer.refresh_progress(project_id)
        except Exception as error:  # the records of the last sync are used
            logger.warning("Progress records of %s could not be refreshed: %s", project_id, error)

    async def _behind(self, project_id: str) -> list[Document]:
        return await self._fetch_async(
            project_id, [ACTIVITY_PROGRESS],
            should=[FieldCondition(key="behind", match=MatchValue(value=True)), FieldCondition(key="late_critical", match=MatchValue(value=True))],
        )

    async def _similar(self, behind: list[Document], exclude_ids: set[str], before_day: date | None = None) -> list[Document]:
        """For each behind activity (late critical first), the most similar past approved logbook
        work of the projects in scope (invoke: embedding + filtered search + rerank)."""
        if self.scope.query_filter(record_types=SIMILAR_RECORD_TYPES) is None:
            return []  # contractors: no logbook records, so nothing is searched
        found: list[Document] = []
        seen = set(exclude_ids)
        for document in _behind_first(behind)[:MAX_SIMILAR_QUERIES]:
            if len(found) >= MAX_SIMILAR:
                break
            code = document.metadata.get("activity_code")
            query = f"{code} {document.metadata.get('description') or ''}".strip()
            try:
                similar = await asyncio.to_thread(
                    self.invoke, query, record_types=list(SIMILAR_RECORD_TYPES), top_n=SIMILAR_PER_ACTIVITY,
                    exclude_ids=frozenset(seen), before_day=before_day,
                )
            except Exception as error:  # Gemini or Cohere unavailable or over quota: the required records still count
                logger.warning("Similar records for activity %s could not be retrieved; the similar part stops: %s", code, error)
                break
            for item in similar[: min(SIMILAR_PER_ACTIVITY, MAX_SIMILAR - len(found))]:
                item.metadata["for_activity"] = code
                seen.add(item.metadata["point_id"])
                found.append(item)
        return found

    # --- The two memoranda (Stage 4) ------------------------------------------------------------

    async def for_daily_memorandum(self, project_id: uuid.UUID | str, day: date) -> list[Document]:
        """Required: that date's verified logbook and approved matches, the project's progress,
        the progress of the activities worked on that day and of the late or behind ones, and the
        activities planned in the next MEMORANDUM_DAYS_AHEAD days. Similar: past approved
        logbook work (up to that date) like each behind activity."""
        project_id = str(project_id)
        if not self.scope.allows_project(project_id):
            return []
        await self._refresh(project_id)
        that_day = FieldCondition(key="day", match=MatchValue(value=day.toordinal()))
        logbook = await self._fetch_async(project_id, [LOGBOOK, LINE_MATCH], that_day)
        progress = await self._fetch_async(project_id, [PROJECT_PROGRESS])
        behind = await self._behind(project_id)
        worked_codes = sorted({d.metadata["activity_code"] for d in logbook if d.metadata.get("record_type") == LINE_MATCH})
        worked = await self._fetch_async(project_id, [ACTIVITY_PROGRESS], FieldCondition(key="activity_code", match=MatchAny(any=worked_codes))) if worked_codes else []
        upcoming = await self._fetch_async(
            project_id, [ACTIVITY],
            FieldCondition(key="day", range=Range(lte=(day + timedelta(days=MEMORANDUM_DAYS_AHEAD)).toordinal())),
            FieldCondition(key="finish_day", range=Range(gte=(day + timedelta(days=1)).toordinal())),
        )
        required = _unique(_order([*logbook, *progress, *worked, *behind, *upcoming]))
        similar = await self._similar(behind, {d.metadata["point_id"] for d in required}, before_day=day)
        return [*required, *similar]

    async def for_catch_up_plan(self, project_id: uuid.UUID | str, *, with_similar: bool = True) -> list[Document]:
        """Required: the project's progress, the behind or late-critical activities (activity and
        progress records, with the remaining work days and amounts), the latest approved logbook
        work on each (RECENT_WORK_PER_ACTIVITY), and the activities that depend on them
        (successors). Similar: past approved logbook work like each behind activity, unless
        with_similar is False (the Catch-up Plan skips it: one embedding and one rerank request
        per activity, before the AI call)."""
        project_id = str(project_id)
        if not self.scope.allows_project(project_id):
            return []
        await self._refresh(project_id)
        progress = await self._fetch_async(project_id, [PROJECT_PROGRESS])
        behind = await self._behind(project_id)
        codes = sorted({d.metadata["activity_code"] for d in behind})
        activities = recent = successors = []
        if codes:
            in_codes = FieldCondition(key="activity_code", match=MatchAny(any=codes))
            activities = await self._fetch_async(project_id, [ACTIVITY], in_codes)
            matches = await self._fetch_async(project_id, [LINE_MATCH], in_codes)
            recent = []
            for code in codes:
                latest = sorted((d for d in matches if d.metadata.get("activity_code") == code), key=lambda d: d.metadata.get("day") or 0, reverse=True)
                recent += latest[:RECENT_WORK_PER_ACTIVITY]
            successors = [
                d for d in await self._fetch_async(project_id, [ACTIVITY], FieldCondition(key="predecessors", match=MatchAny(any=codes)))
                if d.metadata.get("activity_code") not in codes
            ]
            for document in successors:
                document.metadata["successor_of"] = sorted(set(document.metadata.get("predecessors") or []) & set(codes))
        required = _unique(_order([*progress, *behind, *activities, *recent, *successors]))
        if not with_similar:
            return required
        similar = await self._similar(behind, {d.metadata["point_id"] for d in required})
        return [*required, *similar]

    # --- The other Daily Memo types (exact filters, nothing similar) -----------------------------

    async def _for_logbook_memo(self, project_id: uuid.UUID | str, day: date, section: str | None) -> list[Document]:
        """The header (that date's verified logbook record) and the section record of the same
        date and project. Empty when the date has no verified logbook in the index."""
        project_id = str(project_id)
        if not self.scope.allows_project(project_id):
            return []
        that_day = FieldCondition(key="day", match=MatchValue(value=day.toordinal()))
        header = await self._fetch_async(project_id, [LOGBOOK], that_day)
        if not header:
            return []
        rows = await self._fetch_async(project_id, [section], that_day) if section else []
        return [*header, *rows]

    async def for_manpower_report(self, project_id: uuid.UUID | str, day: date) -> list[Document]:
        return await self._for_logbook_memo(project_id, day, LOGBOOK_MANPOWER)

    async def for_equipment_report(self, project_id: uuid.UUID | str, day: date) -> list[Document]:
        return await self._for_logbook_memo(project_id, day, LOGBOOK_EQUIPMENT)

    async def for_safety_memo(self, project_id: uuid.UUID | str, day: date) -> list[Document]:
        return await self._for_logbook_memo(project_id, day, LOGBOOK_CONCERNS)

    async def for_weather_report(self, project_id: uuid.UUID | str, day: date) -> list[Document]:
        return await self._for_logbook_memo(project_id, day, LOGBOOK_WEATHER)

    async def for_incident_memo(self, project_id: uuid.UUID | str, day: date) -> list[Document]:
        return await self._for_logbook_memo(project_id, day, LOGBOOK_CONCERNS)

    async def for_materials_memo(self, project_id: uuid.UUID | str, day: date) -> list[Document]:
        """Only the header: the memo is written from the manager's notes."""
        return await self._for_logbook_memo(project_id, day, None)

    async def for_quality_memo(self, project_id: uuid.UUID | str, day: date) -> list[Document]:
        return await self._for_logbook_memo(project_id, day, None)

    async def for_memo(self, memo_type: str, project_id: uuid.UUID | str, day: date) -> list[Document]:
        """The records of a Daily Memo type other than the Site Report and Site Instruction Memo."""
        return await getattr(self, MEMO_RETRIEVALS[memo_type])(project_id, day)

    # --- The Weekly Accomplishment Report (Stage 6; exact filters, nothing similar) -------------

    async def for_weekly_report(self, project_id: uuid.UUID | str, monday: date) -> list[Document]:
        """The verified logbooks, approved line matches and logbook concerns of the Monday-Sunday
        week, and the activities planned in the next Monday-Sunday week (their planned dates
        overlap it). No progress refresh and no embedding or rerank call: the report is built by
        code from these records only."""
        project_id = str(project_id)
        if not self.scope.allows_project(project_id):
            return []
        next_monday = monday + timedelta(days=7)
        week = await self._logbook_period(project_id, monday, monday + timedelta(days=6))
        look_ahead = await self._fetch_async(
            project_id, [ACTIVITY],
            FieldCondition(key="day", range=Range(lte=(next_monday + timedelta(days=6)).toordinal())),
            FieldCondition(key="finish_day", range=Range(gte=next_monday.toordinal())),
        )
        return _order([*week, *look_ahead])

    async def _logbook_period(self, project_id: str, first: date, last: date) -> list[Document]:
        """The verified logbooks, approved line matches and logbook concerns dated first..last."""
        in_period = FieldCondition(key="day", range=Range(gte=first.toordinal(), lte=last.toordinal()))
        return await self._fetch_async(project_id, [LOGBOOK, LINE_MATCH, LOGBOOK_CONCERNS], in_period)

    # --- The Monthly Progress Report (Stage 6; exact filters, nothing similar) ------------------

    async def for_monthly_report(self, project_id: uuid.UUID | str, first: date, last: date) -> list[Document]:
        """The verified logbooks, approved line matches and logbook concerns of the month (first
        day to the "as of" date). The progress comes from the progress code, not from records;
        no refresh, embedding or rerank call."""
        project_id = str(project_id)
        if not self.scope.allows_project(project_id):
            return []
        return _order(await self._logbook_period(project_id, first, last))


MEMO_RETRIEVALS = {
    MANPOWER_REPORT: "for_manpower_report",
    EQUIPMENT_REPORT: "for_equipment_report",
    MATERIALS_MEMO: "for_materials_memo",
    SAFETY_MEMO: "for_safety_memo",
    WEATHER_REPORT: "for_weather_report",
    QUALITY_MEMO: "for_quality_memo",
    INCIDENT_MEMO: "for_incident_memo",
}
