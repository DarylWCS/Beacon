"""The budget vocabulary that ships with ct-api (spec D5).

Inserted only when missing, so an activity edited in ct-config is never overwritten.
compare_measure_id names a measure that exists today, or is None until one does
(plan B4); it is display only.
"""
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.budget import BudgetActivity

SYSTEM_ACTIVITIES = [
    {"code": "picks", "display_name": "Picks (shippers)", "unit": "shippers",
     "compare_measure_id": "picks_shippers",
     "description": "Shippers budgeted to be picked (FRD M-047)."},
    {"code": "pick_units", "display_name": "Picks (units)", "unit": "units",
     "compare_measure_id": "pick_units",
     "description": "Units budgeted to be picked."},
    {"code": "received_pallets", "display_name": "Received pallets", "unit": "pallets",
     "compare_measure_id": None,
     "description": "Pallets budgeted to be received (FRD M-034, M-035)."},
    {"code": "received_cases", "display_name": "Received cases", "unit": "cases",
     "compare_measure_id": None,
     "description": "Cases budgeted to be received (FRD M-039)."},
    {"code": "pick_capacity", "display_name": "Picking capacity", "unit": "shippers",
     "compare_measure_id": "picks_shippers",
     "description": "Shippers the warehouse can pick (FRD Appendix C, C-001; M-049)."},
    {"code": "receiving_capacity", "display_name": "Receiving capacity", "unit": "pallets",
     "compare_measure_id": None,
     "description": "Pallets the warehouse can receive (FRD Appendix C, C-002)."},
]


async def seed_budget_activities(db: AsyncSession) -> int:
    """Insert the activities that are missing. Returns how many were added."""
    added = 0
    for row in SYSTEM_ACTIVITIES:
        if await db.get(BudgetActivity, row["code"]) is None:
            db.add(BudgetActivity(**row))
            added += 1
    await db.commit()
    return added
