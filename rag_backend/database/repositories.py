import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from rag_backend.database.models import (
    ContractorNotification,
    DailyLogbook,
    DocumentMetadata,
    DssDocument,
    LogbookLineLink,
    LogbookLineLinkHistory,
    LogbookLineMatch,
    ManagerAlert,
    PertCpmRevision,
    Project,
    ProjectActivity,
    ProjectLetter,
    ProjectMember,
    ProjectProgressStatus,
    ProjectSchedulePeriod,
    User,
    UserSession,
    AuditLogEntry,
    WeeklyReport,
    ContractChange,
    MonthlyReport,
    SwaUpload,
)
from rag_backend.services.progress import NOTIFIED_STATUSES
from rag_backend.services.roles import ADMIN, NOTIFICATION_ROLES, PENDING, PROGRESS_NOTIFICATION_ROLES

# Every document is a project file (PERT-CPM baseline and revisions, Daily Logbook scans),
# managed on the project pages. The former personal documents (no document_type) of the
# document Q&A were removed in NEW-11 (migration 0023).


class DocumentMetadataRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_project_document(
        self,
        *,
        file_id: uuid.UUID,
        filename: str,
        user_id: str,
        project_id: uuid.UUID,
        document_type: str,
        storage_key: str,
        size_bytes: int,
        also_add: Sequence[object] = (),
    ) -> DocumentMetadata:
        """A project document whose original file is kept in document storage.

        also_add: rows saved in the same commit (for example the managers' upload alert).
        """
        document = DocumentMetadata(
            file_id=file_id,
            filename=filename,
            user_id=user_id,
            project_id=project_id,
            document_type=document_type,
            storage_key=storage_key,
            size_bytes=size_bytes,
        )
        self.session.add(document)
        await self.session.flush()  # rows in also_add may refer to the document
        self.session.add_all(list(also_add))
        await self.session.commit()
        await self.session.refresh(document)
        return document

    async def get_project_document(
        self, project_id: uuid.UUID, document_type: str
    ) -> DocumentMetadata | None:
        """The project's document of this type (for example its PERT-CPM baseline)."""
        stmt = (
            select(DocumentMetadata)
            .where(
                DocumentMetadata.project_id == project_id,
                DocumentMetadata.document_type == document_type,
            )
            .order_by(DocumentMetadata.upload_date)
            .limit(1)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def has_documents(self, user_id: str) -> bool:
        """Whether this username uploaded any file (the project files keep the uploader's username)."""
        stmt = select(DocumentMetadata.file_id).where(DocumentMetadata.user_id == user_id).limit(1)
        result = await self.session.execute(stmt)
        return result.first() is not None

    async def delete_document(self, file_id: uuid.UUID) -> None:
        document = await self.session.get(DocumentMetadata, file_id)
        if document is not None:
            await self.session.delete(document)
            await self.session.commit()


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_username(self, username: str) -> User | None:
        result = await self.session.execute(select(User).where(User.username == username))
        return result.scalar_one_or_none()

    async def get_by_id(self, user_id: uuid.UUID) -> User | None:
        return await self.session.get(User, user_id)

    async def get_by_email(self, email: str) -> User | None:
        result = await self.session.execute(select(User).where(User.email == email.lower()))
        return result.scalar_one_or_none()

    async def get_by_google_subject(self, subject: str) -> User | None:
        result = await self.session.execute(select(User).where(User.google_subject_id == subject))
        return result.scalar_one_or_none()

    async def count_by_role(self) -> dict[str, int]:
        result = await self.session.execute(select(User.role, func.count()).group_by(User.role))
        return {role: int(count) for role, count in result.all()}

    async def count_inactive(self) -> int:
        result = await self.session.execute(
            select(func.count()).select_from(User).where(User.is_active.is_(False))
        )
        return int(result.scalar_one())

    async def list_users(self) -> list[User]:
        result = await self.session.execute(select(User).order_by(User.username))
        return list(result.scalars().all())

    async def create_user(
        self,
        username: str,
        password_hash: str | None,
        *,
        role: str = PENDING,
        email: str | None = None,
        name: str | None = None,
        google_subject_id: str | None = None,
    ) -> User:
        user = User(
            username=username,
            password_hash=password_hash,
            role=role,
            email=email.lower() if email else None,
            name=name,
            google_subject_id=google_subject_id,
            is_active=True,
        )
        self.session.add(user)
        await self.session.commit()
        await self.session.refresh(user)
        return user

    async def update_user(
        self,
        user: User,
        *,
        password_hash: str | None = None,
        is_active: bool | None = None,
        role: str | None = None,
        email: str | None = None,
        name: str | None = None,
        google_subject_id: str | None = None,
    ) -> User:
        if password_hash is not None:
            user.password_hash = password_hash
        if is_active is not None:
            user.is_active = is_active
        if role is not None:
            user.role = role
        if email is not None:
            user.email = email.lower()
        if name is not None:
            user.name = name
        if google_subject_id is not None:
            user.google_subject_id = google_subject_id
        await self.session.commit()
        await self.session.refresh(user)
        return user

    async def record_failed_login(self, user: User, *, max_attempts: int, lock_seconds: int, now: datetime) -> bool:
        """Count a wrong password; at max_attempts the account is locked (and the count starts
        again). Returns True when this attempt locked it."""
        user.failed_login_count = (user.failed_login_count or 0) + 1
        locked = user.failed_login_count >= max_attempts
        if locked:
            user.failed_login_count = 0
            user.locked_until = now + timedelta(seconds=lock_seconds)
        await self.session.commit()
        return locked

    async def clear_lock(self, user: User) -> None:
        """After a successful sign-in, or "Unlock" by an admin."""
        user.failed_login_count = 0
        user.locked_until = None
        await self.session.commit()

    async def list_locked(self, now: datetime) -> list[User]:
        result = await self.session.execute(select(User).where(User.locked_until > now).order_by(User.locked_until))
        return list(result.scalars().all())


class UserSessionRepository:
    """Signed-in sessions (Stage 7). A session is active while not revoked and not expired."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, user_session: UserSession) -> UserSession:
        self.session.add(user_session)
        await self.session.commit()
        return user_session

    async def get(self, session_id: str) -> UserSession | None:
        return await self.session.get(UserSession, session_id)

    async def touch(self, user_session: UserSession, now: datetime) -> None:
        user_session.last_seen_at = now
        await self.session.commit()

    async def revoke(self, user_session: UserSession, *, by: str, now: datetime) -> None:
        user_session.revoked_at, user_session.revoked_by = now, by
        await self.session.commit()

    async def revoke_all_for_user(self, user_id: uuid.UUID, *, by: str, now: datetime, keep: str | None = None) -> int:
        """End every active session of one user (after a password change), except `keep`."""
        conditions = [UserSession.user_id == user_id, UserSession.revoked_at.is_(None), UserSession.expires_at > now]
        if keep is not None:
            conditions.append(UserSession.id != keep)
        result = await self.session.execute(update(UserSession).where(*conditions).values(revoked_at=now, revoked_by=by))
        await self.session.commit()
        return int(result.rowcount or 0)

    async def list_active(self, now: datetime) -> list[UserSession]:
        result = await self.session.execute(
            select(UserSession)
            .where(UserSession.revoked_at.is_(None), UserSession.expires_at > now)
            .order_by(UserSession.last_seen_at.desc())
        )
        return list(result.scalars().all())

    async def purge_ended(self, before: datetime) -> int:
        """Delete sessions that expired or were revoked before `before` (they can never be used again)."""
        result = await self.session.execute(
            delete(UserSession).where(or_(UserSession.expires_at < before, UserSession.revoked_at < before))
        )
        await self.session.commit()
        return int(result.rowcount or 0)


@dataclass(frozen=True)
class AuditFilters:
    user: str | None = None
    action: str | None = None
    since: datetime | None = None
    until: datetime | None = None


class AuditLogRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    @staticmethod
    def _conditions(filters: AuditFilters) -> list:
        conditions = []
        if filters.user:
            # What the user did, and what was done to their account.
            conditions.append(or_(AuditLogEntry.actor == filters.user, and_(AuditLogEntry.target_type == "user", AuditLogEntry.target_id == filters.user)))
        if filters.action:
            conditions.append(AuditLogEntry.action == filters.action)
        if filters.since is not None:
            conditions.append(AuditLogEntry.created_at >= filters.since)
        if filters.until is not None:
            conditions.append(AuditLogEntry.created_at < filters.until)
        return conditions

    async def page(self, filters: AuditFilters, *, offset: int, limit: int) -> tuple[list[AuditLogEntry], int]:
        """Newest first, and the number of entries matching the filters."""
        conditions = self._conditions(filters)
        total = (await self.session.execute(select(func.count()).select_from(AuditLogEntry).where(*conditions))).scalar_one()
        result = await self.session.execute(
            select(AuditLogEntry).where(*conditions)
            .order_by(AuditLogEntry.created_at.desc(), AuditLogEntry.id).offset(offset).limit(limit)
        )
        return list(result.scalars().all()), int(total)

    async def last_sign_in(self, username: str, *, other_than_session: str | None) -> datetime | None:
        """When the user last signed in, not counting the sign-in of the given session."""
        conditions = [AuditLogEntry.action == "login_success", AuditLogEntry.actor == username]
        if other_than_session:
            conditions.append(or_(AuditLogEntry.target_id.is_(None), AuditLogEntry.target_id != other_than_session))
        result = await self.session.execute(
            select(AuditLogEntry.created_at).where(*conditions).order_by(AuditLogEntry.created_at.desc()).limit(1)
        )
        return result.scalar_one_or_none()

    async def count_by(self, column, action: str, since: datetime, limit: int) -> list[tuple[str | None, int, datetime]]:
        """(value, entries, latest) of one action since a time, grouped by actor or IP, most first."""
        result = await self.session.execute(
            select(column, func.count(), func.max(AuditLogEntry.created_at))
            .where(AuditLogEntry.action == action, AuditLogEntry.created_at >= since)
            .group_by(column).order_by(func.count().desc(), func.max(AuditLogEntry.created_at).desc()).limit(limit)
        )
        return [(value, int(count), latest) for value, count, latest in result.all()]

    async def purge(self, before: datetime) -> int:
        result = await self.session.execute(delete(AuditLogEntry).where(AuditLogEntry.created_at < before))
        await self.session.commit()
        return int(result.rowcount or 0)


class ProjectRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_project(
        self,
        project_code: str,
        name: str,
        location: str,
        start_date: date,
        end_date: date,
        latitude: float | None = None,
        longitude: float | None = None,
        status: str = "planning",
        *,
        creator_id: uuid.UUID | None = None,
    ) -> Project:
        """Create a project; with creator_id, the manager who creates it becomes its first member
        in the same commit (both are saved, or neither)."""
        project = Project(
            id=uuid.uuid4(),
            project_code=project_code,
            name=name,
            location=location,
            latitude=latitude,
            longitude=longitude,
            start_date=start_date,
            end_date=end_date,
            status=status,
        )
        try:
            self.session.add(project)
            if creator_id is not None:
                await self.session.flush()  # the project row first: the membership refers to it
                self.session.add(ProjectMember(project_id=project.id, user_id=creator_id))
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        await self.session.refresh(project)
        return project

    async def update_location(self, project: Project, *, latitude: float, longitude: float) -> Project:
        project.latitude = latitude
        project.longitude = longitude
        await self.session.commit()
        await self.session.refresh(project)
        return project

    async def get_project(self, project_id: uuid.UUID) -> Project | None:
        return await self.session.get(Project, project_id)

    async def get_project_by_code(self, project_code: str) -> Project | None:
        result = await self.session.execute(select(Project).where(Project.project_code == project_code))
        return result.scalar_one_or_none()

    async def create_project_with_baseline(
        self,
        *,
        project_code: str,
        name: str,
        location: str,
        start_date: date,
        end_date: date,
        latitude: float | None,
        longitude: float | None,
        status: str,
        document: DocumentMetadata,
        creator_id: uuid.UUID | None = None,
    ) -> Project:
        """Create a project and its baseline document in ONE commit (with creator_id, also the
        creating manager's membership).

        Either all exist afterwards or none does (a duplicate project code raises
        IntegrityError and nothing is saved). The project row is inserted first: the document
        and the membership refer to it, and the models have no relationship() that would order
        the inserts.
        """
        project = Project(
            id=uuid.uuid4(),
            project_code=project_code,
            name=name,
            location=location,
            latitude=latitude,
            longitude=longitude,
            start_date=start_date,
            end_date=end_date,
            status=status,
        )
        document.project_id = project.id
        try:
            self.session.add(project)
            await self.session.flush()  # the project row first, in the same transaction
            self.session.add(document)
            if creator_id is not None:
                self.session.add(ProjectMember(project_id=project.id, user_id=creator_id))
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        await self.session.refresh(project)
        return project

    async def get_member(self, project_id: uuid.UUID, user_id: uuid.UUID) -> ProjectMember | None:
        stmt = select(ProjectMember).where(
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == user_id,
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def add_member(self, project_id: uuid.UUID, user_id: uuid.UUID) -> ProjectMember:
        member = ProjectMember(project_id=project_id, user_id=user_id)
        self.session.add(member)
        await self.session.commit()
        await self.session.refresh(member)
        return member

    async def list_members(self, project_id: uuid.UUID) -> list[tuple[ProjectMember, User]]:
        """Each membership of the project with its user, ordered by username."""
        stmt = (
            select(ProjectMember, User)
            .join(User, ProjectMember.user_id == User.id)
            .where(ProjectMember.project_id == project_id)
            .order_by(User.username)
        )
        result = await self.session.execute(stmt)
        return [(member, user) for member, user in result.all()]

    async def remove_member(self, member: ProjectMember) -> None:
        """Delete only the membership row; the user account is kept."""
        await self.session.delete(member)
        await self.session.commit()

    async def list_projects_for_user(self, user_id: uuid.UUID) -> list[Project]:
        stmt = (
            select(Project)
            .join(ProjectMember, ProjectMember.project_id == Project.id)
            .where(ProjectMember.user_id == user_id)
            .order_by(Project.start_date.desc(), Project.project_code)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def list_projects(self) -> list[Project]:
        """Every project (for the roles that manage all projects), in the same order as above."""
        stmt = select(Project).order_by(Project.start_date.desc(), Project.project_code)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def list_assignable_users(self, project_id: uuid.UUID) -> list[User]:
        """Active users with a project role (not pending, not admin) who are not yet members."""
        members = select(ProjectMember.user_id).where(ProjectMember.project_id == project_id)
        stmt = (
            select(User)
            .where(User.is_active.is_(True), User.role.not_in((PENDING, ADMIN)), User.id.not_in(members))
            .order_by(User.username)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())


class ProjectActivityRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_for_project(self, project_id: uuid.UUID) -> list[ProjectActivity]:
        result = await self.session.execute(
            select(ProjectActivity).where(ProjectActivity.project_id == project_id).order_by(ProjectActivity.sort_order)
        )
        return list(result.scalars().all())

    async def replace(
        self, project_id: uuid.UUID, activities: list[ProjectActivity], periods: list[ProjectSchedulePeriod] | None = None
    ) -> None:
        """Replace the project's whole activity list and the bar chart's period headers in one
        transaction (all or nothing)."""
        try:
            await self.session.execute(delete(ProjectActivity).where(ProjectActivity.project_id == project_id))
            await self.session.execute(delete(ProjectSchedulePeriod).where(ProjectSchedulePeriod.project_id == project_id))
            self.session.add_all(activities)
            self.session.add_all(periods or [])
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise

    async def list_periods(self, project_id: uuid.UUID) -> list[ProjectSchedulePeriod]:
        result = await self.session.execute(
            select(ProjectSchedulePeriod).where(ProjectSchedulePeriod.project_id == project_id).order_by(ProjectSchedulePeriod.sort_order)
        )
        return list(result.scalars().all())


class PertCpmRevisionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_for_project(self, project_id: uuid.UUID) -> list[tuple[PertCpmRevision, DocumentMetadata]]:
        result = await self.session.execute(
            select(PertCpmRevision, DocumentMetadata)
            .join(DocumentMetadata, DocumentMetadata.file_id == PertCpmRevision.document_id)
            .where(PertCpmRevision.project_id == project_id)
            .order_by(PertCpmRevision.revision_number.desc())
        )
        return [(revision, document) for revision, document in result.all()]

    async def get(self, project_id: uuid.UUID, revision_id: uuid.UUID) -> tuple[PertCpmRevision, DocumentMetadata] | None:
        result = await self.session.execute(
            select(PertCpmRevision, DocumentMetadata)
            .join(DocumentMetadata, DocumentMetadata.file_id == PertCpmRevision.document_id)
            .where(PertCpmRevision.project_id == project_id, PertCpmRevision.id == revision_id)
        )
        row = result.first()
        return (row[0], row[1]) if row else None

    async def next_number(self, project_id: uuid.UUID) -> int:
        result = await self.session.execute(
            select(func.max(PertCpmRevision.revision_number)).where(PertCpmRevision.project_id == project_id)
        )
        return int(result.scalar_one() or 0) + 1

    async def create(self, document: DocumentMetadata, revision: PertCpmRevision) -> PertCpmRevision:
        """The stored file's row and the revision, in ONE commit."""
        try:
            self.session.add(document)
            await self.session.flush()  # the revision refers to the document row
            self.session.add(revision)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        await self.session.refresh(revision)
        return revision

    async def record_review(
        self, revision: PertCpmRevision, *, decision: str, note: str, reviewer: str
    ) -> PertCpmRevision | None:
        """Record the review once (None when it was already reviewed). A confirmed significant
        change adds the managers' plan-change alert and a notice for every active contractor
        member of the project in the same commit."""
        try:
            result = await self.session.execute(
                update(PertCpmRevision)
                .where(PertCpmRevision.id == revision.id, PertCpmRevision.review_status == "pending_review")
                .values(review_status=decision, review_note=note, reviewed_by=reviewer, reviewed_at=datetime.now(timezone.utc))
                .execution_options(synchronize_session=False)
            )
            if result.rowcount != 1:
                await self.session.rollback()
                return None
            if decision == "confirmed_significant":
                self.session.add(
                    ManagerAlert(
                        project_id=revision.project_id, kind="plan_change_confirmed", revision_id=revision.id,
                        document_id=revision.document_id, dedupe_key=f"plan_change_confirmed:{revision.id}",
                    )
                )
                recipients = await self.session.execute(
                    select(User.id)
                    .join(ProjectMember, ProjectMember.user_id == User.id)
                    .where(ProjectMember.project_id == revision.project_id, User.role.in_(NOTIFICATION_ROLES), User.is_active.is_(True))
                )
                message = f"PERT-CPM revision {revision.revision_number} was confirmed as a significant plan change."
                self.session.add_all(
                    ContractorNotification(
                        recipient_id=user_id, kind="plan_change", project_id=revision.project_id, revision_id=revision.id, message=message
                    )
                    for user_id in recipients.scalars().all()
                )
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        await self.session.refresh(revision)
        return revision


class ManagerAlertRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_alerts(self, project_ids: list[uuid.UUID] | None, limit: int = 100) -> list[tuple]:
        """Alerts with their project, file and revision; project_ids None means every project."""
        stmt = (
            select(ManagerAlert, Project, DocumentMetadata, PertCpmRevision)
            .join(Project, Project.id == ManagerAlert.project_id)
            .outerjoin(DocumentMetadata, DocumentMetadata.file_id == ManagerAlert.document_id)
            .outerjoin(PertCpmRevision, PertCpmRevision.id == ManagerAlert.revision_id)
            .order_by(ManagerAlert.created_at.desc())
            .limit(limit)
        )
        if project_ids is not None:
            stmt = stmt.where(ManagerAlert.project_id.in_(project_ids))
        rows = (await self.session.execute(stmt)).all()
        # An upload alert of a revised file shows that revision's current review status.
        file_ids = [document.file_id for _, _, document, _ in rows if document is not None]
        by_document: dict[uuid.UUID, PertCpmRevision] = {}
        if file_ids:
            found = await self.session.execute(select(PertCpmRevision).where(PertCpmRevision.document_id.in_(file_ids)))
            by_document = {revision.document_id: revision for revision in found.scalars().all()}
        return [
            (alert, project, document, revision or (by_document.get(document.file_id) if document is not None else None))
            for alert, project, document, revision in rows
        ]


class DssDocumentRepository:
    """The DSS documents of a project (Daily Memorandum, Catch-up Plan Memorandum). A generation
    runs in the background: claim_generation() marks the document "generating" (one run at a
    time; a run with no sign of life since stale_before counts as stopped), and
    finish_generation() stores its result only if that run is still the current one."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(self, document: DssDocument) -> DssDocument:
        try:
            self.session.add(document)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        await self.session.refresh(document)
        return document

    async def get(self, project_id: uuid.UUID, document_id: uuid.UUID) -> DssDocument | None:
        document = await self.session.get(DssDocument, document_id)
        return document if document is not None and document.project_id == project_id else None

    async def list_for_project(self, project_id: uuid.UUID) -> list[DssDocument]:
        result = await self.session.execute(
            select(DssDocument).where(DssDocument.project_id == project_id).order_by(DssDocument.created_at.desc(), DssDocument.id)
        )
        return list(result.scalars().all())

    async def claim_generation(self, document: DssDocument, *, username: str, now: datetime, stale_before: datetime) -> datetime | None:
        """Mark a draft or failed document (or one whose run stopped) as generating; the run's
        start time, or None while another run is active or the document was sent."""
        result = await self.session.execute(
            update(DssDocument)
            .where(
                DssDocument.id == document.id,
                or_(
                    DssDocument.status.in_(("draft", "failed")),
                    and_(DssDocument.status == "generating", or_(DssDocument.started_at.is_(None), DssDocument.started_at < stale_before)),
                ),
            )
            .values(status="generating", error=None, started_at=now, updated_by=username, updated_at=now)
            .execution_options(synchronize_session=False)
        )
        await self.session.commit()
        if result.rowcount != 1:
            return None
        await self.session.refresh(document)
        return now

    async def finish_generation(self, document_id: uuid.UUID, *, started_at: datetime, **values) -> bool:
        """Store the run's result (draft or failed) unless a newer run took over meanwhile."""
        now = datetime.now(timezone.utc)
        result = await self.session.execute(
            update(DssDocument)
            .where(DssDocument.id == document_id, DssDocument.status == "generating", DssDocument.started_at == started_at)
            .values(**values, updated_at=now)
            .execution_options(synchronize_session=False)
        )
        await self.session.commit()
        return result.rowcount == 1

    async def save(self, document: DssDocument) -> DssDocument:
        document.updated_at = datetime.now(timezone.utc)
        try:
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        await self.session.refresh(document)
        return document

    async def delete(self, document: DssDocument) -> None:
        """The document and, once sent, its letter and the contractor's notification, in ONE commit."""
        letter_id = document.letter_id
        try:
            await self.session.delete(document)
            await self.session.flush()
            if letter_id is not None:
                await self.session.execute(delete(ContractorNotification).where(ContractorNotification.letter_id == letter_id))
                await self.session.execute(delete(ProjectLetter).where(ProjectLetter.id == letter_id))
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise

    async def send(self, document: DssDocument, letter: ProjectLetter, *, username: str) -> tuple[ProjectLetter, ContractorNotification]:
        """The letter, its notification and the document marked sent, in ONE commit."""
        letter.id = letter.id or uuid.uuid4()
        notification = ContractorNotification(recipient_id=letter.recipient_id, letter_id=letter.id)
        now = datetime.now(timezone.utc)
        try:
            self.session.add(letter)
            await self.session.flush()
            self.session.add(notification)
            document.status, document.letter_id, document.sent_by = "sent", letter.id, username
            document.sent_at = document.sent_at or now
            document.updated_by, document.updated_at = username, now
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        await self.session.refresh(letter)
        await self.session.refresh(notification)
        await self.session.refresh(document)
        return letter, notification


class WeeklyReportRepository:
    """The generated Weekly Accomplishment Reports of a project (never edited: a week generated
    again is a new row)."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(self, report: WeeklyReport) -> WeeklyReport:
        try:
            self.session.add(report)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        await self.session.refresh(report)
        return report

    async def get(self, project_id: uuid.UUID, report_id: uuid.UUID) -> WeeklyReport | None:
        report = await self.session.get(WeeklyReport, report_id)
        return report if report is not None and report.project_id == project_id else None

    async def delete(self, report: WeeklyReport) -> None:
        try:
            await self.session.delete(report)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise

    async def list_for_project(self, project_id: uuid.UUID) -> list[WeeklyReport]:
        """Latest week first; within a week, the latest generation first."""
        result = await self.session.execute(
            select(WeeklyReport)
            .where(WeeklyReport.project_id == project_id)
            .order_by(WeeklyReport.week_start.desc(), WeeklyReport.created_at.desc(), WeeklyReport.id)
        )
        return list(result.scalars().all())


class SwaUploadRepository:
    """The SWAs a manager uploaded for a project (each upload is a row)."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(self, upload: SwaUpload) -> SwaUpload:
        try:
            self.session.add(upload)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        await self.session.refresh(upload)
        return upload

    async def get(self, project_id: uuid.UUID, upload_id: uuid.UUID) -> SwaUpload | None:
        upload = await self.session.get(SwaUpload, upload_id)
        return upload if upload is not None and upload.project_id == project_id else None

    async def list_for_project(self, project_id: uuid.UUID) -> list[SwaUpload]:
        result = await self.session.execute(
            select(SwaUpload).where(SwaUpload.project_id == project_id).order_by(SwaUpload.as_of.desc(), SwaUpload.uploaded_at.desc())
        )
        return list(result.scalars().all())

    async def for_date(self, project_id: uuid.UUID, day: date) -> list[SwaUpload]:
        """The SWAs saved for that reporting date (a new one replaces them)."""
        result = await self.session.execute(
            select(SwaUpload).where(SwaUpload.project_id == project_id, SwaUpload.as_of == day).order_by(SwaUpload.uploaded_at.desc())
        )
        return list(result.scalars().all())

    async def latest_on_or_before(self, project_id: uuid.UUID, day: date) -> SwaUpload | None:
        """The SWA progress starts from on that day: the latest as of that day (the latest upload of that date)."""
        result = await self.session.execute(
            select(SwaUpload)
            .where(SwaUpload.project_id == project_id, SwaUpload.as_of <= day)
            .order_by(SwaUpload.as_of.desc(), SwaUpload.uploaded_at.desc())
            .limit(1)
        )
        return result.scalars().first()

    async def delete(self, upload: SwaUpload) -> None:
        try:
            await self.session.delete(upload)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise


class MonthlyReportRepository:
    """The generated Monthly Progress Reports of a project (a month generated again is a new row;
    only the contract values on a report's statement are edited, see save_contract)."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(self, report: MonthlyReport) -> MonthlyReport:
        try:
            self.session.add(report)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        await self.session.refresh(report)
        return report

    async def get(self, project_id: uuid.UUID, report_id: uuid.UUID) -> MonthlyReport | None:
        report = await self.session.get(MonthlyReport, report_id)
        return report if report is not None and report.project_id == project_id else None

    async def delete(self, report: MonthlyReport) -> None:
        """The report only: the contract changes stay (their history; later reports use the latest)."""
        try:
            await self.session.delete(report)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise

    async def list_for_project(self, project_id: uuid.UUID) -> list[MonthlyReport]:
        """Latest month first; within a month, the latest generation first."""
        result = await self.session.execute(
            select(MonthlyReport)
            .where(MonthlyReport.project_id == project_id)
            .order_by(MonthlyReport.month_start.desc(), MonthlyReport.created_at.desc(), MonthlyReport.id)
        )
        return list(result.scalars().all())

    async def save_contract(self, report: MonthlyReport, change: ContractChange, content: dict) -> MonthlyReport:
        """The new contract change (kept as history) and the report's revised content, in ONE commit."""
        try:
            self.session.add(change)
            report.content = content
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        await self.session.refresh(report)
        return report


class ContractChangeRepository:
    """A project's contract changes: every save is kept; the latest applies."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(self, change: ContractChange) -> ContractChange:
        try:
            self.session.add(change)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        await self.session.refresh(change)
        return change

    async def history(self, project_id: uuid.UUID) -> list[ContractChange]:
        """Latest first."""
        result = await self.session.execute(
            select(ContractChange).where(ContractChange.project_id == project_id).order_by(ContractChange.created_at.desc(), ContractChange.id)
        )
        return list(result.scalars().all())

    async def latest(self, project_id: uuid.UUID) -> ContractChange | None:
        changes = await self.history(project_id)
        return changes[0] if changes else None


class LetterRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def send(self, letter: ProjectLetter) -> tuple[ProjectLetter, ContractorNotification]:
        """The letter and its notification for the recipient, in ONE commit."""
        letter.id = letter.id or uuid.uuid4()
        notification = ContractorNotification(recipient_id=letter.recipient_id, letter_id=letter.id)
        try:
            self.session.add(letter)
            await self.session.flush()  # the notification refers to the letter row
            self.session.add(notification)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        await self.session.refresh(letter)
        await self.session.refresh(notification)
        return letter, notification

    async def get_with_notification(self, letter_id: uuid.UUID) -> tuple[ProjectLetter, ContractorNotification | None] | None:
        """The letter and its notification (None once the recipient's account was deleted)."""
        result = await self.session.execute(
            select(ProjectLetter, ContractorNotification)
            .outerjoin(ContractorNotification, ContractorNotification.letter_id == ProjectLetter.id)
            .where(ProjectLetter.id == letter_id)
        )
        row = result.first()
        return (row[0], row[1]) if row else None

    async def list_for_project(self, project_id: uuid.UUID) -> list[tuple]:
        """(letter, recipient, notification); the recipient and notification are None once the
        recipient's account was deleted (the letter stays, with the recipient's username)."""
        result = await self.session.execute(
            select(ProjectLetter, User, ContractorNotification)
            .outerjoin(User, User.id == ProjectLetter.recipient_id)
            .outerjoin(ContractorNotification, ContractorNotification.letter_id == ProjectLetter.id)
            .where(ProjectLetter.project_id == project_id)
            .order_by(ProjectLetter.sent_at.desc())
        )
        return [tuple(row) for row in result.all()]

    def _notifications_for(self, recipient_id: uuid.UUID):
        # Only this user's notifications, on projects they are still a member of. letter is None
        # for a progress or plan change notice; revision is the letter's or the plan change's.
        return (
            select(ContractorNotification, ProjectLetter, Project, PertCpmRevision)
            .outerjoin(ProjectLetter, ProjectLetter.id == ContractorNotification.letter_id)
            .join(Project, Project.id == func.coalesce(ProjectLetter.project_id, ContractorNotification.project_id))
            .join(ProjectMember, (ProjectMember.project_id == Project.id) & (ProjectMember.user_id == recipient_id))
            .outerjoin(PertCpmRevision, PertCpmRevision.id == func.coalesce(ProjectLetter.revision_id, ContractorNotification.revision_id))
            .where(
                ContractorNotification.recipient_id == recipient_id,
                or_(ContractorNotification.letter_id.is_(None), ProjectLetter.recipient_id == recipient_id),
            )
        )

    async def list_notifications(self, recipient_id: uuid.UUID, limit: int = 100) -> list[tuple]:
        stmt = self._notifications_for(recipient_id).order_by(ContractorNotification.created_at.desc()).limit(limit)
        return [tuple(row) for row in (await self.session.execute(stmt)).all()]

    async def get_notification(self, recipient_id: uuid.UUID, notification_id: uuid.UUID) -> tuple | None:
        stmt = self._notifications_for(recipient_id).where(ContractorNotification.id == notification_id)
        row = (await self.session.execute(stmt)).first()
        return tuple(row) if row else None

    async def mark_read(self, notification: ContractorNotification) -> ContractorNotification:
        if notification.read_at is None:
            notification.read_at = datetime.now(timezone.utc)
            await self.session.commit()
            await self.session.refresh(notification)
        return notification


def weather_clock(data: dict) -> dict[str, str] | None:
    """A logbook's weather clock (slot -> condition); None when the clock could not be read."""
    clock = data.get("weather")
    return dict(clock) if isinstance(clock, dict) and not data.get("weatherUnread") else None


class DailyLogbookRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_for_project(self, project_id: uuid.UUID) -> list[tuple[DailyLogbook, DocumentMetadata]]:
        result = await self.session.execute(
            select(DailyLogbook, DocumentMetadata)
            .join(DocumentMetadata, DocumentMetadata.file_id == DailyLogbook.document_id)
            .where(DailyLogbook.project_id == project_id)
            .order_by(DailyLogbook.log_date.desc())
        )
        return [(logbook, document) for logbook, document in result.all()]

    async def get(self, project_id: uuid.UUID, logbook_id: uuid.UUID) -> tuple[DailyLogbook, DocumentMetadata] | None:
        result = await self.session.execute(
            select(DailyLogbook, DocumentMetadata)
            .join(DocumentMetadata, DocumentMetadata.file_id == DailyLogbook.document_id)
            .where(DailyLogbook.project_id == project_id, DailyLogbook.id == logbook_id)
        )
        row = result.first()
        return (row[0], row[1]) if row else None

    async def get_by_date(self, project_id: uuid.UUID, log_date: date) -> tuple[DailyLogbook, DocumentMetadata] | None:
        result = await self.session.execute(
            select(DailyLogbook, DocumentMetadata)
            .join(DocumentMetadata, DocumentMetadata.file_id == DailyLogbook.document_id)
            .where(DailyLogbook.project_id == project_id, DailyLogbook.log_date == log_date)
        )
        row = result.first()
        return (row[0], row[1]) if row else None

    async def create(
        self, document: DocumentMetadata, logbook: DailyLogbook, *, replacing: tuple[DailyLogbook, DocumentMetadata] | None = None
    ) -> DailyLogbook:
        """The scan's row and the logbook in ONE commit; an unverified draft it replaces is removed
        in the same commit (all or nothing). A verified logbook is never replaced here."""
        try:
            if replacing is not None:
                old_logbook, old_document = replacing
                removed = await self.session.execute(
                    delete(DailyLogbook)
                    .where(DailyLogbook.id == old_logbook.id, DailyLogbook.status == "needs_review")
                    .execution_options(synchronize_session=False)
                )
                if removed.rowcount != 1:
                    raise LookupError("The draft to replace was verified or removed meanwhile.")
                await self.session.execute(delete(DocumentMetadata).where(DocumentMetadata.file_id == old_document.file_id))
            self.session.add(document)
            await self.session.flush()  # the logbook refers to the document row
            self.session.add(logbook)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        await self.session.refresh(logbook)
        return logbook

    async def save_review(self, logbook: DailyLogbook, *, data: dict, cl_no: str | None, reviewer: str, verify: bool) -> DailyLogbook | None:
        """Save the reviewed values (and verify) only while the logbook is still unverified.
        None when it was verified meanwhile."""
        values: dict = {"reviewed_data": data, "cl_no": cl_no, "reviewed_by": reviewer, "updated_at": datetime.now(timezone.utc)}
        if verify:
            values |= {"status": "verified", "verified_by": reviewer, "verified_at": datetime.now(timezone.utc)}
        try:
            result = await self.session.execute(
                update(DailyLogbook)
                .where(DailyLogbook.id == logbook.id, DailyLogbook.status == "needs_review")
                .values(**values)
                .execution_options(synchronize_session=False)
            )
            if result.rowcount != 1:
                await self.session.rollback()
                return None
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        await self.session.refresh(logbook)
        return logbook

    async def claim_matching(self, logbook: DailyLogbook, *, now: datetime, stale_before: datetime) -> datetime | None:
        """Mark the line matching as running, in one atomic update, unless a run whose last sign
        of life (heartbeat) is after stale_before is still running. The start time identifies
        this run; None when another run is active. The failed lines of the previous run are
        kept (the run reads them to redo only those). updated_at is kept: the logbook's values
        do not change."""
        try:
            result = await self.session.execute(
                update(DailyLogbook)
                .where(
                    DailyLogbook.id == logbook.id,
                    or_(
                        DailyLogbook.matching_status != "running",
                        DailyLogbook.matching_heartbeat_at.is_(None),
                        DailyLogbook.matching_heartbeat_at < stale_before,
                    ),
                )
                .values(
                    matching_status="running", matching_error=None, matching_started_at=now, matching_heartbeat_at=now,
                    matching_finished_at=None, updated_at=DailyLogbook.updated_at,
                )
                .execution_options(synchronize_session=False)
            )
            claimed = result.rowcount == 1
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        await self.session.refresh(logbook)
        return now if claimed else None

    async def matching_progress(self, logbook_id: uuid.UUID, *, started_at: datetime, failed_lines: list | None = None) -> bool:
        """A sign of life of the run that started at started_at (after each batch), optionally
        with the lines failed so far. False when that run was cut off and another one started:
        it should stop."""
        values: dict = {"matching_heartbeat_at": datetime.now(timezone.utc), "updated_at": DailyLogbook.updated_at}
        if failed_lines is not None:
            values["matching_failed_lines"] = failed_lines
        try:
            result = await self.session.execute(
                update(DailyLogbook)
                .where(DailyLogbook.id == logbook_id, DailyLogbook.matching_started_at == started_at)
                .values(**values)
                .execution_options(synchronize_session=False)
            )
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        return result.rowcount == 1

    async def finish_matching(
        self, logbook_id: uuid.UUID, *, started_at: datetime, error: str | None, failed_lines: list | None = None
    ) -> None:
        """Record the end of the run that started at started_at ("done", or "failed" with the
        reason and the lines that failed). A run that was cut off and started again meanwhile
        changes nothing."""
        now = datetime.now(timezone.utc)
        try:
            await self.session.execute(
                update(DailyLogbook)
                .where(DailyLogbook.id == logbook_id, DailyLogbook.matching_started_at == started_at)
                .values(
                    matching_status="failed" if error else "done", matching_error=error,
                    matching_failed_lines=failed_lines or None, matching_finished_at=now, matching_heartbeat_at=now,
                    updated_at=DailyLogbook.updated_at,
                )
                .execution_options(synchronize_session=False)
            )
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise

    async def delete_draft(self, logbook: DailyLogbook) -> bool:
        """Remove an unverified logbook and its scan's row (False when it was verified meanwhile)."""
        try:
            result = await self.session.execute(
                delete(DailyLogbook)
                .where(DailyLogbook.id == logbook.id, DailyLogbook.status == "needs_review")
                .execution_options(synchronize_session=False)
            )
            if result.rowcount != 1:
                await self.session.rollback()
                return False
            await self.session.execute(delete(DocumentMetadata).where(DocumentMetadata.file_id == logbook.document_id))
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        return True

    async def verified_values(self, project_id: uuid.UUID) -> dict[date, dict]:
        """Each verified logbook's date and its verified values (LogbookData shape), oldest first."""
        result = await self.session.execute(
            select(DailyLogbook.log_date, DailyLogbook.reviewed_data, DailyLogbook.extracted_data)
            .where(DailyLogbook.project_id == project_id, DailyLogbook.status == "verified")
            .order_by(DailyLogbook.log_date)
        )
        return {log_date: (reviewed if reviewed is not None else extracted) or {} for log_date, reviewed, extracted in result.all()}

    async def verified_dates(self, project_id: uuid.UUID) -> list[date]:
        result = await self.session.execute(
            select(DailyLogbook.log_date).where(DailyLogbook.project_id == project_id, DailyLogbook.status == "verified")
        )
        return list(result.scalars().all())

    async def verified_between(self, project_id: uuid.UUID, first: date, last: date) -> list[DailyLogbook]:
        """The verified logbooks dated first..last (inclusive), oldest first."""
        result = await self.session.execute(
            select(DailyLogbook)
            .where(
                DailyLogbook.project_id == project_id, DailyLogbook.status == "verified",
                DailyLogbook.log_date >= first, DailyLogbook.log_date <= last,
            )
            .order_by(DailyLogbook.log_date)
        )
        return list(result.scalars().all())

    async def never_matched(self, project_id: uuid.UUID) -> list[DailyLogbook]:
        """Verified logbooks whose lines were never matched: no AI match and no link at all (for
        example verified before the matching existed, or when it was unavailable), oldest first."""
        result = await self.session.execute(
            select(DailyLogbook)
            .where(
                DailyLogbook.project_id == project_id,
                DailyLogbook.status == "verified",
                ~select(LogbookLineMatch.id).where(LogbookLineMatch.logbook_id == DailyLogbook.id).exists(),
                ~select(LogbookLineLink.id).where(LogbookLineLink.logbook_id == DailyLogbook.id).exists(),
            )
            .order_by(DailyLogbook.log_date)
        )
        return list(result.scalars().all())

    async def verified_weather(self, project_id: uuid.UUID) -> dict[date, dict[str, str] | None]:
        """Each verified logbook's date and its verified weather clock (slot -> condition); None
        when the clock could not be read (no weather data)."""
        return {log_date: weather_clock(data) for log_date, data in (await self.verified_values(project_id)).items()}


class UserDeletionRepository:
    """Deletes a user account in ONE transaction. Removed: the account, its project memberships
    and its contractor notifications. Kept: all project history (project files too); it records
    usernames (uploads, entries, reviews, links, letters), and a letter's recipient_id becomes
    NULL while the letter keeps the recipient's username."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def count_active_admins(self) -> int:
        result = await self.session.execute(
            select(func.count()).select_from(User).where(User.role == ADMIN, User.is_active.is_(True))
        )
        return int(result.scalar_one())

    async def delete(self, user: User) -> dict[str, int]:
        session = self.session
        try:
            counts = {
                "memberships": (await session.execute(delete(ProjectMember).where(ProjectMember.user_id == user.id))).rowcount,
                "notifications": (
                    await session.execute(delete(ContractorNotification).where(ContractorNotification.recipient_id == user.id))
                ).rowcount,
                "letters_kept": (
                    await session.execute(update(ProjectLetter).where(ProjectLetter.recipient_id == user.id).values(recipient_id=None))
                ).rowcount,
            }
            # DSS documents addressed to the user keep the username (like their letters).
            await session.execute(update(DssDocument).where(DssDocument.recipient_id == user.id).values(recipient_id=None))
            # Its sessions end with it (the audit log keeps the username).
            await session.execute(delete(UserSession).where(UserSession.user_id == user.id))
            await session.execute(delete(User).where(User.id == user.id))
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        return counts


class ProjectDeletionRepository:
    """Deletes a project and ALL its data in ONE transaction (all or nothing).

    Several foreign keys are ON DELETE RESTRICT, so the children are deleted explicitly, children
    before their parents, instead of relying on cascades. The stored files and the documents'
    vectors are outside the database: the caller removes them only after the commit.
    """

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def documents(self, project_id: uuid.UUID) -> list[DocumentMetadata]:
        """Every document row of the project: PERT-CPM baseline and revisions, logbook scans."""
        revision_files = select(PertCpmRevision.document_id).where(PertCpmRevision.project_id == project_id)
        logbook_files = select(DailyLogbook.document_id).where(DailyLogbook.project_id == project_id)
        result = await self.session.execute(
            select(DocumentMetadata).where(
                or_(
                    DocumentMetadata.project_id == project_id,
                    DocumentMetadata.file_id.in_(revision_files),
                    DocumentMetadata.file_id.in_(logbook_files),
                )
            )
        )
        return list(result.scalars().all())

    def _letters(self, project_id: uuid.UUID):
        return select(ProjectLetter.id).where(ProjectLetter.project_id == project_id)

    def _scopes(self, project_id: uuid.UUID, document_ids: list[uuid.UUID]) -> list[tuple[str, type, object]]:
        """(name, table, condition) in deletion order: every child before the rows it refers to."""
        return [
            ("logbook link history", LogbookLineLinkHistory, LogbookLineLinkHistory.project_id == project_id),
            ("logbook links", LogbookLineLink, LogbookLineLink.project_id == project_id),
            ("logbook line matches", LogbookLineMatch, LogbookLineMatch.project_id == project_id),
            ("daily logbooks", DailyLogbook, DailyLogbook.project_id == project_id),
            ("memoranda", DssDocument, DssDocument.project_id == project_id),
            ("weekly reports", WeeklyReport, WeeklyReport.project_id == project_id),
            ("monthly reports", MonthlyReport, MonthlyReport.project_id == project_id),
            ("contract changes", ContractChange, ContractChange.project_id == project_id),
            ("SWA uploads", SwaUpload, SwaUpload.project_id == project_id),
            (
                "notifications", ContractorNotification,
                or_(ContractorNotification.project_id == project_id, ContractorNotification.letter_id.in_(self._letters(project_id))),
            ),
            ("alerts", ManagerAlert, or_(ManagerAlert.project_id == project_id, ManagerAlert.document_id.in_(document_ids))),
            ("letters", ProjectLetter, ProjectLetter.project_id == project_id),
            ("PERT-CPM revisions", PertCpmRevision, PertCpmRevision.project_id == project_id),
            ("activities", ProjectActivity, ProjectActivity.project_id == project_id),
            ("schedule periods", ProjectSchedulePeriod, ProjectSchedulePeriod.project_id == project_id),
            ("progress status", ProjectProgressStatus, ProjectProgressStatus.project_id == project_id),
            ("members", ProjectMember, ProjectMember.project_id == project_id),
            ("documents", DocumentMetadata, DocumentMetadata.file_id.in_(document_ids)),
            ("project", Project, Project.id == project_id),
        ]

    async def summary(self, project_id: uuid.UUID) -> dict[str, int]:
        """How many rows of each kind deleting the project removes (shown before confirming)."""
        document_ids = [document.file_id for document in await self.documents(project_id)]
        counts = {}
        for name, table, condition in self._scopes(project_id, document_ids):
            if table is Project:
                continue
            counts[name] = int((await self.session.execute(select(func.count()).select_from(table).where(condition))).scalar_one())
        return counts

    async def delete(self, project_id: uuid.UUID) -> tuple[dict[str, int], list[DocumentMetadata]]:
        """Delete everything in one commit. Returns the deleted counts and document rows (for the
        files and vectors to remove afterwards). Any failure rolls everything back and re-raises."""
        try:
            documents = await self.documents(project_id)
            counts: dict[str, int] = {}
            for name, table, condition in self._scopes(project_id, [document.file_id for document in documents]):
                result = await self.session.execute(delete(table).where(condition).execution_options(synchronize_session=False))
                counts[name] = result.rowcount
            if counts.get("project") != 1:
                raise LookupError("The project was deleted at the same time.")
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        return counts, documents


class ProgressStatusRepository:
    """The last progress status of each project, and the contractors' notices when it changes."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, project_id: uuid.UUID) -> ProjectProgressStatus | None:
        return await self.session.get(ProjectProgressStatus, project_id)

    async def record(
        self, project_id: uuid.UUID, *, status: str, as_of: date, planned: float, actual: float, slippage: float, message: str
    ) -> int:
        """Store the status just evaluated. When it CHANGED to far ahead, ahead, behind or critical,
        notify every active contractor member of the project in the same commit. A project without
        a stored status counts as on track. Returns the number of notices created (0 when another
        request recorded a change at the same time)."""
        values = {"status": status, "as_of": as_of, "planned_percent": planned, "actual_percent": actual, "slippage": slippage}
        notices: list[ContractorNotification] = []
        try:
            row = await self.get(project_id)
            previous = row.status if row is not None else "on_track"
            if row is None:
                self.session.add(ProjectProgressStatus(project_id=project_id, **values))
            else:
                # Only from the status read above: a concurrent change makes this a no-op.
                result = await self.session.execute(
                    update(ProjectProgressStatus)
                    .where(ProjectProgressStatus.project_id == project_id, ProjectProgressStatus.status == previous)
                    .values(**values, updated_at=datetime.now(timezone.utc))
                    .execution_options(synchronize_session=False)
                )
                if result.rowcount != 1:
                    await self.session.rollback()
                    return 0
            if status != previous and status in NOTIFIED_STATUSES:
                recipients = await self.session.execute(
                    select(User.id)
                    .join(ProjectMember, ProjectMember.user_id == User.id)
                    .where(ProjectMember.project_id == project_id, User.role.in_(PROGRESS_NOTIFICATION_ROLES), User.is_active.is_(True))
                )
                notices = [
                    ContractorNotification(recipient_id=user_id, kind="progress_status", project_id=project_id, progress_status=status, message=message)
                    for user_id in recipients.scalars().all()
                ]
                self.session.add_all(notices)
            await self.session.commit()
        except IntegrityError:  # another request stored this project's first status at the same time
            await self.session.rollback()
            return 0
        except Exception:
            await self.session.rollback()
            raise
        return len(notices)


def link_values(link: LogbookLineLink) -> dict:
    """A link's values for the history (JSON)."""
    return {
        "link_type": link.link_type,
        "activity_code": link.activity_code,
        "quantity": link.quantity,
        "unit": link.unit,
        "percent": link.percent,
        "completed": bool(link.completed),
        "line_text": link.line_text,
    }


class LogbookLineMatchRepository:
    """The AI's matches of verified logbook lines, and the site engineer's decision on each."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_for_logbook(self, logbook_id: uuid.UUID) -> list[LogbookLineMatch]:
        result = await self.session.execute(select(LogbookLineMatch).where(LogbookLineMatch.logbook_id == logbook_id))
        return list(result.scalars().all())

    async def replace_pending(self, logbook_id: uuid.UUID, lines: set[tuple[str, int]], matches: list[LogbookLineMatch]) -> None:
        """Store a new matching of these lines (category, line index; one batch) in one commit.
        Lines the site engineer already decided on keep their match and decision; every other
        of these lines gets the new match. The logbook's other lines are not touched."""
        if not lines:
            return
        try:
            decided = {
                (row.category, row.line_index)
                for row in await self.list_for_logbook(logbook_id)
                if row.decision != "pending"
            }
            await self.session.execute(
                delete(LogbookLineMatch).where(
                    LogbookLineMatch.logbook_id == logbook_id,
                    LogbookLineMatch.decision == "pending",
                    or_(*(and_(LogbookLineMatch.category == category, LogbookLineMatch.line_index == index) for category, index in lines)),
                )
            )
            self.session.add_all([
                match for match in matches if (match.category, match.line_index) in lines and (match.category, match.line_index) not in decided
            ])
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise

    def decide(self, match: LogbookLineMatch, decision: str, decided_by: str | None) -> None:
        """Record the site engineer's decision (committed with the link change that caused it)."""
        match.decision = decision
        match.decided_by = decided_by
        match.decided_at = datetime.now(timezone.utc) if decided_by else None
        self.session.add(match)


class LogbookLineLinkRepository:
    """Links of verified logbook lines to PERT-CPM activities; every change is written to the
    history in the same commit."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_for_logbook(self, logbook_id: uuid.UUID) -> list[LogbookLineLink]:
        result = await self.session.execute(select(LogbookLineLink).where(LogbookLineLink.logbook_id == logbook_id))
        return list(result.scalars().all())

    async def list_activity_links(self, project_id: uuid.UUID) -> list[LogbookLineLink]:
        """Every activity link (approved match) of the project, oldest date first."""
        result = await self.session.execute(
            select(LogbookLineLink)
            .where(LogbookLineLink.project_id == project_id, LogbookLineLink.link_type == "activity")
            .order_by(LogbookLineLink.log_date, LogbookLineLink.entered_at)
        )
        return list(result.scalars().all())

    async def history(self, logbook_id: uuid.UUID) -> list[LogbookLineLinkHistory]:
        result = await self.session.execute(
            select(LogbookLineLinkHistory)
            .where(LogbookLineLinkHistory.logbook_id == logbook_id)
            .order_by(LogbookLineLinkHistory.changed_at)
        )
        return list(result.scalars().all())

    async def save(self, link: LogbookLineLink, *, before: dict | None, changed_by: str) -> LogbookLineLink:
        """Create (before=None) or update a link, with its history row, in one commit."""
        try:
            self.session.add(link)
            await self.session.flush()
            self.session.add(
                LogbookLineLinkHistory(
                    project_id=link.project_id, logbook_id=link.logbook_id, link_id=link.id, category=link.category,
                    line_index=link.line_index, action="created" if before is None else "updated",
                    before=before, after=link_values(link), changed_by=changed_by,
                )
            )
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        await self.session.refresh(link)
        return link

    async def save_many(self, changes: list[tuple[LogbookLineLink, dict | None]], *, changed_by: str) -> None:
        """Create or update several links (each with its previous values, None when new) and
        their history rows in one commit: all of them are saved, or none."""
        try:
            for link, _ in changes:
                self.session.add(link)
            await self.session.flush()
            for link, before in changes:
                self.session.add(
                    LogbookLineLinkHistory(
                        project_id=link.project_id, logbook_id=link.logbook_id, link_id=link.id, category=link.category,
                        line_index=link.line_index, action="created" if before is None else "updated",
                        before=before, after=link_values(link), changed_by=changed_by,
                    )
                )
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise

    async def remove(self, link: LogbookLineLink, *, changed_by: str) -> None:
        """Remove a link (the line becomes "not linked"); the history keeps what it was. Changes
        already added to the session (a match decision) are committed with it."""
        try:
            self.session.add(
                LogbookLineLinkHistory(
                    project_id=link.project_id, logbook_id=link.logbook_id, link_id=link.id, category=link.category,
                    line_index=link.line_index, action="removed", before=link_values(link), after=None, changed_by=changed_by,
                )
            )
            await self.session.execute(delete(LogbookLineLink).where(LogbookLineLink.id == link.id))
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
