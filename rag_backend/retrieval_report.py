"""Print what the project retriever (Stage 3) returns for the two memoranda, to check it
on real data before Stage 4 generates them.

Usage (from the project root, or inside the backend container):
    python -m rag_backend.retrieval_report --project CODE [--date YYYY-MM-DD] [--as USERNAME]

For the Daily Memorandum (of --date; default: the project's latest verified logbook, else today)
and the Catch-up Plan, it prints the "required" records (exact filters) and the "similar" ones
(embedding search + rerank; the Daily Memorandum only, as generated) separately: record type,
date, activity code and text. --as uses
that account's access scope (role and project membership); without it, a manager's scope.
The progress records are refreshed first when they are of an earlier date than today. The
similar part uses one Gemini embedding and one Cohere rerank request per activity it queries.
"""

import argparse
import asyncio
import sys
from collections.abc import Callable
from datetime import date

from langchain_core.documents import Document
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from rag_backend.database.repositories import DailyLogbookRepository, ProjectRepository, UserRepository
from rag_backend.services import local_time
from rag_backend.services.project_retriever import REQUIRED, SIMILAR, ProjectRecordRetriever, RecordScope, scope_for_account
from rag_backend.services.roles import MANAGER


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m rag_backend.retrieval_report", description="Print the records retrieved for the memoranda.")
    parser.add_argument("--project", metavar="CODE", required=True, help="the project code")
    parser.add_argument("--date", metavar="YYYY-MM-DD", help="the Daily Memorandum's date (default: the latest verified logbook)")
    parser.add_argument("--as", dest="username", metavar="USERNAME", help="use this account's access scope (default: a manager's)")
    return parser


def _line(document: Document) -> str:
    meta = document.metadata
    where = " ".join(part for part in (meta.get("date") or "-", meta.get("activity_code") or "") if part)
    extra = []
    if meta.get("for_activity"):
        extra.append(f"similar to {meta['for_activity']}")
    if meta.get("score") is not None:
        extra.append(f"score {meta['score']:.3f}")
    if meta.get("successor_of"):
        extra.append(f"successor of {', '.join(meta['successor_of'])}")
    note = f" ({'; '.join(extra)})" if extra else ""
    return f"  [{meta.get('record_type')}] {where}{note}\n      {document.page_content}"


def report(title: str, documents: list[Document]) -> list[str]:
    lines = [title]
    for retrieval, heading in ((REQUIRED, "Required (exact filters)"), (SIMILAR, "Similar (embedding search + rerank)")):
        group = [document for document in documents if document.metadata.get("retrieval") == retrieval]
        counts: dict[str, int] = {}
        for document in group:
            counts[document.metadata.get("record_type", "?")] = counts.get(document.metadata.get("record_type", "?"), 0) + 1
        summary = ", ".join(f"{name} {count}" for name, count in counts.items()) or "none"
        lines.append(f" {heading}: {len(group)} records ({summary})")
        lines += [_line(document) for document in group]
    return lines


async def run(
    args: argparse.Namespace,
    *,
    session_factory: async_sessionmaker[AsyncSession],
    make_retriever: Callable[[RecordScope], ProjectRecordRetriever],
    out: Callable[[str], None] = print,
) -> int:
    async with session_factory() as db_session:
        project = await ProjectRepository(db_session).get_project_by_code(args.project.strip())
        if project is None:
            out(f"No project has the code {args.project!r}.")
            return 2
        if args.username:
            user = await UserRepository(db_session).get_by_username(args.username.strip())
            if user is None:
                out(f"No account is named {args.username!r}.")
                return 2
            scope, who = await scope_for_account(user, db_session), f"{user.username} ({user.role})"
        else:
            scope, who = RecordScope.for_user(MANAGER, []), "a manager"
        if args.date:
            try:
                day = date.fromisoformat(args.date.strip())
            except ValueError:
                out("Enter the date as YYYY-MM-DD.")
                return 2
        else:
            verified = [logbook.log_date for logbook, _ in await DailyLogbookRepository(db_session).list_for_project(project.id) if logbook.status == "verified"]
            day = max(verified, default=local_time.today())
    retriever = make_retriever(scope)
    out(f"Project {project.project_code}, scope of {who}.")
    for line in report(f"\nDaily Memorandum of {day.isoformat()}", await retriever.for_daily_memorandum(project.id, day)):
        out(line)
    # As the Catch-up Plan is generated: without the similar part.
    for line in report("\nCatch-up Plan", await retriever.for_catch_up_plan(project.id, with_similar=False)):
        out(line)
    return 0


async def main_async(args: argparse.Namespace) -> int:
    from qdrant_client import QdrantClient

    from rag_backend.api.routes import load_project_progress
    from rag_backend.config.settings import get_settings
    from rag_backend.database.postgres import SessionLocal, engine
    from rag_backend.services.embedding_service import ChunkEmbeddingService
    from rag_backend.services.project_index import ProjectIndexer, ProjectRecordStore
    from rag_backend.services.rerank_service import CohereRerankService

    settings = get_settings()
    client = QdrantClient(url=settings.qdrant_url, api_key=settings.qdrant_api_key or None, timeout=60)
    store = ProjectRecordStore(client, settings.qdrant_project_collection)
    embeddings, reranker = ChunkEmbeddingService(), CohereRerankService()
    indexer = ProjectIndexer(
        store, embeddings, SessionLocal, load_project_progress, batch_pause_seconds=settings.project_index_batch_pause_seconds
    )

    def make_retriever(scope: RecordScope) -> ProjectRecordRetriever:
        return ProjectRecordRetriever(store=store, embedding_service=embeddings, rerank_service=reranker, scope=scope, indexer=indexer)

    try:
        return await run(args, session_factory=SessionLocal, make_retriever=make_retriever)
    finally:
        await engine.dispose()


def main() -> None:
    sys.exit(asyncio.run(main_async(build_parser().parse_args())))


if __name__ == "__main__":
    main()
