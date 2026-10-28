"""Rebuild the project knowledge index (Stage 3) from the database.

Usage (from the project root, or inside the backend container):
    python -m rag_backend.reindex_projects [--project CODE] [--full]

Every project (or the one with this project code) is synced: its records are built from the
database, the new or changed ones are embedded (Gemini) and written to the project records
collection (QDRANT_PROJECT_COLLECTION), and the ones that no longer exist are removed. Without
--project, the records of projects that no longer exist are removed too. --full embeds every
record again, changed or not (uses more embedding requests). Prints the number of records of
each type per project. Records are embedded in batches of 100 with a pause between batches
(PROJECT_INDEX_BATCH_PAUSE_SECONDS); when a batch fails (for example 429 quota exceeded), the
batches already saved stay and running the command again continues with the rest.
"""

import argparse
import asyncio
import sys
from collections.abc import Callable

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from rag_backend.database.repositories import ProjectRepository
from rag_backend.services.project_index import ProjectIndexer, ProjectSyncError
from rag_backend.services.project_records import RECORD_TYPES


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m rag_backend.reindex_projects", description="Rebuild the project knowledge index.")
    parser.add_argument("--project", metavar="CODE", help="only this project (its project code)")
    parser.add_argument("--full", action="store_true", help="embed every record again, changed or not")
    return parser


def _counts(counts: dict[str, int]) -> str:
    return ", ".join(f"{record_type} {counts.get(record_type, 0)}" for record_type in RECORD_TYPES)


async def run(args: argparse.Namespace, *, session_factory: async_sessionmaker[AsyncSession], indexer: ProjectIndexer, out: Callable[[str], None] = print) -> int:
    async with session_factory() as db_session:
        projects = ProjectRepository(db_session)
        if args.project:
            project = await projects.get_project_by_code(args.project.strip())
            if project is None:
                out(f"No project has the code {args.project!r}.")
                return 2
            selected = [project]
        else:
            selected = await projects.list_projects()
    for project in selected:
        try:
            result = await indexer.sync_project(project.id, full=args.full)
        except ProjectSyncError as error:
            out(f"{project.project_code}: stopped, {error}. Run the command again to continue.")
            return 1
        counts = await asyncio.to_thread(indexer.store.counts, project.id)
        out(
            f"{project.project_code}: {result.records} records ({_counts(counts)}); "
            f"{result.embedded} embedded, {result.deleted} removed"
        )
    if not args.project:
        known = {str(project.id) for project in selected}
        orphans = sorted(await asyncio.to_thread(indexer.store.project_ids) - known)
        for project_id in orphans:
            await asyncio.to_thread(indexer.store.delete_project, project_id)
        out(f"Removed the records of {len(orphans)} projects that no longer exist." if orphans else "No records of deleted projects were left.")
    return 0


async def main_async(args: argparse.Namespace) -> int:
    from qdrant_client import QdrantClient

    from rag_backend.api.routes import load_project_progress
    from rag_backend.config.settings import get_settings
    from rag_backend.database.postgres import SessionLocal, engine
    from rag_backend.services.embedding_service import ChunkEmbeddingService
    from rag_backend.services.project_index import ProjectRecordStore

    settings = get_settings()
    client = QdrantClient(url=settings.qdrant_url, api_key=settings.qdrant_api_key or None, timeout=60)
    store = ProjectRecordStore(client, settings.qdrant_project_collection)
    indexer = ProjectIndexer(
        store, ChunkEmbeddingService(), SessionLocal, load_project_progress,
        batch_pause_seconds=settings.project_index_batch_pause_seconds,
    )
    try:
        return await run(args, session_factory=SessionLocal, indexer=indexer)
    finally:
        await engine.dispose()


def main() -> None:
    sys.exit(asyncio.run(main_async(build_parser().parse_args())))


if __name__ == "__main__":
    main()
