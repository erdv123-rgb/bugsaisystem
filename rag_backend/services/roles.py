"""Application roles.

Roles are stored in the database (users.role) and only an administrator can change
them. Google sign-in never decides a role: it only proves who the user is.
"""

ADMIN = "admin"
SITE_ENGINEER = "site_engineer"
CONTRACTOR = "contractor"
MANAGER = "manager"
# Signed in, but waiting for an administrator to assign a role. No workspace access.
PENDING = "pending"

ASSIGNED_ROLES: tuple[str, ...] = (ADMIN, SITE_ENGINEER, CONTRACTOR, MANAGER)
ALL_ROLES: tuple[str, ...] = (PENDING, *ASSIGNED_ROLES)

# Roles that may use the document workspace (upload, list, query their own documents).
# Every assigned role keeps the existing workspace features; "pending" has none.
WORKSPACE_ROLES: tuple[str, ...] = ASSIGNED_ROLES

# Roles that may see and manage the members of every project.
PROJECT_ADMIN_ROLES: tuple[str, ...] = (ADMIN, MANAGER)
# Roles that may delete a whole project with ALL its data (members, PERT-CPM, revisions,
# activities, daily logbooks, progress, alerts, letters, notifications and stored files).
PROJECT_DELETER_ROLES: tuple[str, ...] = (MANAGER,)
# Roles that may add or remove project members. A site engineer may only do this on
# projects they are a member of. Contractors never manage members.
PROJECT_MEMBER_MANAGER_ROLES: tuple[str, ...] = (ADMIN, MANAGER, SITE_ENGINEER)
# Roles that may set a project's map location: the roles that create projects (admins and
# managers, and the contractor who submits the PERT-CPM). A contractor only on projects
# they are a member of.
PROJECT_LOCATION_EDITOR_ROLES: tuple[str, ...] = (ADMIN, MANAGER, CONTRACTOR)
# Roles that may enter and edit a project's PERT-CPM activities (only on projects they are
# a member of). Everyone else who can open the project may view them.
PROJECT_ACTIVITY_EDITOR_ROLES: tuple[str, ...] = (CONTRACTOR,)
# Where an activity's work happens (optional, entered by the contractor).
WORK_SETTINGS: tuple[str, ...] = ("outdoor", "indoor", "mixed")
# How activity data entered the system. Only manual entry exists; nothing is extracted from
# the uploaded PERT-CPM file.
ACTIVITY_SOURCES: tuple[str, ...] = ("manual",)

# Main dashboard feeds. Alerts (new PERT-CPM uploads, confirmed plan changes) are for
# managers only; notifications (letters from a manager) are for contractors only. Admins
# and site engineers get neither, and the backend refuses them both.
ALERT_ROLES: tuple[str, ...] = (MANAGER,)
NOTIFICATION_ROLES: tuple[str, ...] = (CONTRACTOR,)
# Managers send letters to a project's contractor.
LETTER_SENDER_ROLES: tuple[str, ...] = (MANAGER,)
# A revised PERT-CPM is uploaded by the project's contractor and reviewed by a manager or a
# site engineer who is a member of the project.
REVISION_UPLOADER_ROLES: tuple[str, ...] = (CONTRACTOR,)
PLAN_REVIEWER_ROLES: tuple[str, ...] = (MANAGER, SITE_ENGINEER)
REVISION_STATUSES: tuple[str, ...] = ("pending_review", "confirmed_significant", "not_significant")
ALERT_KINDS: tuple[str, ...] = ("pert_cpm_uploaded", "plan_change_confirmed")
LETTER_CATEGORIES: tuple[str, ...] = ("plan_change", "project_concern", "other")

# Roles given construction recommendations (AI recommendations and weather notes) for
# planning site work: decision support for the Site Engineer and Manager. Admins too.
RECOMMENDATION_ROLES: tuple[str, ...] = (ADMIN, MANAGER, SITE_ENGINEER)
WEATHER_ADVISORY_ROLES: tuple[str, ...] = RECOMMENDATION_ROLES

# Project document types (document_metadata.document_type) and the roles that may upload
# each one to a project they are a member of. The PERT-CPM is prepared by the contractor
# and is stored as the original file only (it is not parsed or indexed).
PERT_CPM = "pert_cpm"
PROJECT_DOCUMENT_UPLOADERS: dict[str, tuple[str, ...]] = {PERT_CPM: (CONTRACTOR,)}

# Daily Construction Logbook Sheet (SD-ECO-ECO-008). The project's site engineer uploads the
# scanned sheet (read by the LLM) and reviews and verifies the extracted values, only on
# projects they are a member of. Everyone who can open the project may view the logbooks.
# The scan is stored through its own endpoint, never the generic project document upload.
DAILY_LOGBOOK = "daily_logbook"
LOGBOOK_UPLOADER_ROLES: tuple[str, ...] = (SITE_ENGINEER,)
# Review, verify and delete an unverified draft.
LOGBOOK_EDITOR_ROLES: tuple[str, ...] = (SITE_ENGINEER,)
LOGBOOK_STATUSES: tuple[str, ...] = ("needs_review", "verified")
# Actual progress (Stage 2): the project's site engineer links the activity lines of a
# VERIFIED logbook to PERT-CPM activity codes and records that day's accomplishment, only on
# projects they are a member of. Everyone who can open the project may view the progress.
PROGRESS_EDITOR_ROLES: tuple[str, ...] = (SITE_ENGINEER,)
# "activity": the line is work on a PERT-CPM activity; "not_activity": e.g. housekeeping.
LINE_LINK_TYPES: tuple[str, ...] = ("activity", "not_activity")
LINE_LINK_ACTIONS: tuple[str, ...] = ("created", "updated", "removed")
# When the project's progress status changes to far ahead, ahead, behind or critical, these
# members of the project are notified (contractor_notifications, kind "progress_status").
PROGRESS_NOTIFICATION_ROLES: tuple[str, ...] = (CONTRACTOR,)
# What a contractor notification is about: a manager's letter, or a progress status change.
NOTIFICATION_KINDS: tuple[str, ...] = ("letter", "progress_status")

# Every document type stored with its original file (document_metadata.document_type).
STORED_DOCUMENT_TYPES: tuple[str, ...] = (*PROJECT_DOCUMENT_UPLOADERS, DAILY_LOGBOOK)

# Each role has exactly one dashboard (URL slug -> role). A user can only open the
# dashboard of their own database role.
DASHBOARD_ROLES: dict[str, str] = {
    "admin": ADMIN,
    "site-engineer": SITE_ENGINEER,
    "manager": MANAGER,
    "contractor": CONTRACTOR,
    "pending": PENDING,
}
