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

# Roles that may open the project workspace: their projects (as the project rules allow), the
# schedule, progress and weather. The admin manages accounts and security only and never sees
# project data; "pending" has no access at all.
WORKSPACE_ROLES: tuple[str, ...] = (SITE_ENGINEER, CONTRACTOR, MANAGER)
# Roles that may use the personal document workspace (upload, list, ask about and delete their
# own documents). Contractors only view their projects, so they have none.
DOCUMENT_WORKSPACE_ROLES: tuple[str, ...] = (ADMIN, SITE_ENGINEER, MANAGER)

# Roles that open every project, create projects and see the full project list.
PROJECT_ADMIN_ROLES: tuple[str, ...] = (MANAGER,)
# Roles that may delete a whole project with ALL its data (members, PERT-CPM, revisions,
# activities, daily logbooks, progress, alerts, letters, notifications and stored files).
PROJECT_DELETER_ROLES: tuple[str, ...] = (MANAGER,)
# Roles that may add or remove project members. Site engineers and contractors see the members
# of their projects but never change them; admins never see project data.
PROJECT_MEMBER_MANAGER_ROLES: tuple[str, ...] = (MANAGER,)
# Roles that may set a project's map location (also the coordinates when creating a project).
PROJECT_LOCATION_EDITOR_ROLES: tuple[str, ...] = (MANAGER,)
# Roles that may import a project's schedule (PERT-CPM activities) from the item table of the
# contractor's PERT-CPM Excel/CSV file, after verifying the schedule outside the system. Nothing
# is typed in or edited. Everyone else who can open the project may view the activities.
PROJECT_ACTIVITY_EDITOR_ROLES: tuple[str, ...] = (MANAGER,)
# Where an activity's work happens (optional, read from the file's Work Setting column).
WORK_SETTINGS: tuple[str, ...] = ("outdoor", "indoor", "mixed")
# How activity data entered the system: "manual" for schedules typed in before the import
# existed (kept as they are); new schedules are only imported from the item table of the
# PERT-CPM Excel/CSV file, with planned dates from its predecessors (CPM), its Start/Finish
# columns or its bar chart.
ACTIVITY_SOURCES: tuple[str, ...] = ("manual", "import_cpm", "import_dates", "import_bars")
# Sources whose dates come from dependencies (float and the critical path are known).
CPM_ACTIVITY_SOURCES: tuple[str, ...] = ("manual", "import_cpm")

# Main dashboard feeds. Alerts (confirmed plan changes) are for managers only;
# notifications (letters, progress status changes, confirmed plan changes) are for
# contractors only. Admins and site engineers get neither, and the backend refuses them both.
ALERT_ROLES: tuple[str, ...] = (MANAGER,)
NOTIFICATION_ROLES: tuple[str, ...] = (CONTRACTOR,)
# Managers send letters to a project's contractor.
LETTER_SENDER_ROLES: tuple[str, ...] = (MANAGER,)
# A revised PERT-CPM is uploaded by a manager and reviewed by a manager (also their own
# upload) or a site engineer who is a member of the project.
REVISION_UPLOADER_ROLES: tuple[str, ...] = (MANAGER,)
PLAN_REVIEWER_ROLES: tuple[str, ...] = (MANAGER, SITE_ENGINEER)
REVISION_STATUSES: tuple[str, ...] = ("pending_review", "confirmed_significant", "not_significant")
# "pert_cpm_uploaded" is no longer created (the manager is now the uploader); it stays
# allowed so the alerts of earlier contractor uploads are still shown.
ALERT_KINDS: tuple[str, ...] = ("pert_cpm_uploaded", "plan_change_confirmed")
LETTER_CATEGORIES: tuple[str, ...] = ("plan_change", "project_concern", "other")

# Roles given construction recommendations (AI recommendations and weather notes) for
# planning site work: decision support for the Site Engineer and Manager.
RECOMMENDATION_ROLES: tuple[str, ...] = (MANAGER, SITE_ENGINEER)
WEATHER_ADVISORY_ROLES: tuple[str, ...] = RECOMMENDATION_ROLES

# Project document types (document_metadata.document_type) and the roles that may upload
# each one. The PERT-CPM is prepared by the contractor, verified by the manager outside the
# system and uploaded by the manager; it is stored as the original file only (not parsed or
# indexed). The roles here must be able to open every project (PROJECT_ADMIN_ROLES).
PERT_CPM = "pert_cpm"
PROJECT_DOCUMENT_UPLOADERS: dict[str, tuple[str, ...]] = {PERT_CPM: (MANAGER,)}

# Daily Construction Logbook Sheet (SD-ECO-ECO-008). The project's site engineer uploads the
# scanned sheet (read by the LLM) and reviews and verifies the extracted values, only on
# projects they are a member of. The roles in LOGBOOK_VIEWER_ROLES who can open the project
# may view the logbooks; contractors see none (only the progress computed from them).
# The scan is stored through its own endpoint, never the generic project document upload.
DAILY_LOGBOOK = "daily_logbook"
LOGBOOK_UPLOADER_ROLES: tuple[str, ...] = (SITE_ENGINEER,)
# Review, verify and delete an unverified draft.
LOGBOOK_EDITOR_ROLES: tuple[str, ...] = (SITE_ENGINEER,)
LOGBOOK_STATUSES: tuple[str, ...] = ("needs_review", "verified")
# View the logbooks: list, details, scans and the line links.
LOGBOOK_VIEWER_ROLES: tuple[str, ...] = (SITE_ENGINEER, MANAGER)
# Actual progress (Stage 2): the project's site engineer links the activity lines of a
# VERIFIED logbook to PERT-CPM activity codes and records that day's accomplishment, only on
# projects they are a member of. Everyone who can open the project (contractors too) may
# view the progress.
PROGRESS_EDITOR_ROLES: tuple[str, ...] = (SITE_ENGINEER,)
# "activity": the line is work on a PERT-CPM activity; "not_activity": e.g. housekeeping.
LINE_LINK_TYPES: tuple[str, ...] = ("activity", "not_activity")
LINE_LINK_ACTIONS: tuple[str, ...] = ("created", "updated", "removed")
# The AI's match of a verified logbook line (logbook_line_matches): a status hint only when the
# line's text says so, and the site engineer's decision on the proposal.
LINE_MATCH_HINTS: tuple[str, ...] = ("started", "ongoing", "completed")
LINE_MATCH_DECISIONS: tuple[str, ...] = ("pending", "approved", "changed", "rejected", "not_activity")
# The AI matching of a verified logbook's lines, run in the background (daily_logbooks.matching_status).
LINE_MATCHING_STATUSES: tuple[str, ...] = ("idle", "running", "done", "failed")
# When the project's progress status changes to far ahead, ahead, behind or critical, these
# members of the project are notified (contractor_notifications, kind "progress_status").
PROGRESS_NOTIFICATION_ROLES: tuple[str, ...] = (CONTRACTOR,)
# What a contractor notification is about: a manager's letter, a progress status change, or
# a PERT-CPM revision confirmed as a significant plan change (sent to the same members).
NOTIFICATION_KINDS: tuple[str, ...] = ("letter", "progress_status", "plan_change")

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
