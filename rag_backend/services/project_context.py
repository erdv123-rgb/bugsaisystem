"""Construction data the weather notes cannot consider yet (MISSING_DATA), reported to the user
instead of being guessed (weather_advisory.MISSING_PROJECT_DATA lists the labels).

The numbered facts that the former AI recommendations used were removed in Stage 4: the Daily
Memorandum and the Catch-up Plan build their own facts (services/dss_documents.py).
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class MissingData:
    key: str
    label: str
    reason: str
    integration_needed: str


# Construction data that was not stored as structured data when the weather notes were built
# (the reasons below are the texts of that time; only the labels are shown).
MISSING_DATA: tuple[MissingData, ...] = (
    MissingData(
        "pert_cpm_activities",
        "PERT-CPM activities, durations, dependencies and deadlines",
        "The PERT-CPM is stored as the original file only; its activities are not available as data.",
        "Structured activity records for each project, imported by a manager from the item table of the "
        "PERT-CPM Excel/CSV file on Schedule setup.",
    ),
    MissingData(
        "daily_logbook",
        "Daily Log Book entries (manpower, equipment, activities, weather, concerns)",
        "Daily Log Book scans are uploaded, read with OCR, reviewed by the Site Engineer and stored per project "
        "and date, but logbook entries are not used by the recommendations yet.",
        "Adding the project's verified Daily Log Book entries to the recommendation facts.",
    ),
    MissingData(
        "accomplishment",
        "Actual accomplishment and progress percentages",
        "Weekly and monthly accomplishment reports are blank forms only; no progress records are stored.",
        "Stored accomplishment records (weekly/monthly reports or Daily Log Book progress) linked to PERT-CPM activities.",
    ),
    MissingData(
        "costs",
        "Project costs and contract amount",
        "The project record has no cost fields, and PERT-CPM costing is in the file only.",
        "Cost fields on the project or structured PERT-CPM cost data.",
    ),
)
