"""The project's Bill of Quantities (BOQ): the ONE place the reports get the BOQ items and the
Project Cost from (the Weekly Accomplishment Report now; the Monthly Progress Report and the SWA
later).

TEMPORARY SOURCE: no official BOQ is stored yet, so the items are the BOQ columns imported with
the PERT-CPM schedule (project_activities: item No./code, description, unit, quantity, unit cost,
amount). When the official BOQ is added, only boq_items() changes; the reports keep calling it.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from rag_backend.database.models import Project
from rag_backend.database.repositories import ProjectActivityRepository

# Where the items come from now (kept with each report that uses them).
BOQ_SOURCE = "PERT-CPM item table (temporary BOQ)"


@dataclass(frozen=True)
class BoqItem:
    item_no: str
    description: str
    unit: str | None
    quantity: float | None
    unit_cost: float | None
    amount: float | None
    # The PERT-CPM activity whose actual % is this item's accomplishment. TEMPORARY: each item is
    # its own activity; the official BOQ will need its own item-to-activity link.
    activity_code: str
    work_group: str | None = None


async def boq_items(project: Project | uuid.UUID, db_session: AsyncSession) -> list[BoqItem]:
    """The project's BOQ items in the schedule's order. TEMPORARY: read from the PERT-CPM
    activities (item No., else the activity code)."""
    project_id = project.id if isinstance(project, Project) else project
    return [
        BoqItem(
            item_no=activity.item_no or activity.code, description=activity.description, unit=activity.unit,
            quantity=activity.quantity, unit_cost=activity.unit_cost, amount=activity.amount,
            activity_code=activity.code, work_group=activity.work_group,
        )
        for activity in await ProjectActivityRepository(db_session).list_for_project(project_id)
    ]


def project_cost(items: list[BoqItem]) -> float:
    """Project Cost: the sum of the items' amounts (items without an amount add nothing)."""
    return round(sum(item.amount for item in items if item.amount is not None), 2)
