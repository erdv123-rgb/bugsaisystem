"""Test helper: a schedule saved the only way the API allows, by importing a PERT-CPM file.

Activities are written as a CSV item table (Item No. = the code). A list with dependencies gets
a Predecessor column (CPM dates); a list without any gets Start and Finish columns, each activity
starting on the project start date.
"""

import csv
import io
from datetime import date, timedelta

PROJECT_START = date(2026, 1, 5)  # the start date of the test projects


def _number(value) -> str:
    return "" if value is None else f"{value:g}"


def schedule_csv(activities: list[dict], start: date = PROJECT_START) -> bytes:
    with_dependencies = any(activity.get("predecessors") for activity in activities)
    header = ["Item No.", "Work Description", "Unit", "Quantity", "Unit Cost", "Amount", "No. of Days", "Work Setting"]
    header += ["Predecessor"] if with_dependencies else ["Start", "Finish"]
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(header)
    for activity in activities:
        row = [
            activity["code"], activity["description"], activity.get("unit") or "", _number(activity.get("quantity")),
            _number(activity.get("unit_cost")), _number(activity.get("amount")), activity["duration_days"],
            activity.get("work_setting") or "",
        ]
        if with_dependencies:
            row.append(", ".join(activity.get("predecessors", [])))
        else:
            finish = start + timedelta(days=max(activity["duration_days"], 1) - 1)
            row += [start.isoformat(), finish.isoformat()]
        writer.writerow(row)
    return buffer.getvalue().encode()


def import_url(project: str) -> str:
    return f"/api/v1/projects/{project}/activities/import"


def activities_url(project: str) -> str:
    return f"/api/v1/projects/{project}/activities"


async def save_schedule(client, headers, project: str, activities: list[dict], filename: str = "schedule.csv"):
    """Preview the file, then save it with the preview's import_hash. Returns the first refusal,
    or the save's response."""
    content = schedule_csv(activities)
    preview = await client.post(import_url(project), headers=headers, files={"file": (filename, content)})
    if preview.status_code != 200:
        return preview
    return await client.put(
        activities_url(project), headers=headers, data={"import_hash": preview.json()["import_hash"]}, files={"file": (filename, content)}
    )
