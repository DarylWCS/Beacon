"""Rules a budget must satisfy before it is saved, beyond its own fields (plan B10).

Two budgets double count in dv_budget when they cover the same day for the same scope
and activity. So, among non-deleted rows of one tenant, company, facility, warehouse and
activity, two rows conflict when their periods overlap and their scopes meet: the same
section, or either one the whole warehouse (section ''). That covers both cases the
plan names: a month row against day rows for the same days, and a whole-warehouse row
against section rows. Two sections of one warehouse never conflict. A row with exactly
the same natural key is the same budget (an upsert), not a conflict.

A whole request is checked together, against the database and against itself, so a bulk
file is applied whole or not at all.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.budgets import periods
from app.models.budget import KEY_COLUMNS, Budget, BudgetActivity
from app.models.tenant import TenantCompany
from app.schemas.budget import Problem

GROUP_COLUMNS = ("tenant_id", "company_code", "facility_code", "warehouse_code", "activity_code")


@dataclass(frozen=True)
class Candidate:
    """A row being saved: its natural key fields and where it sits in the request."""
    index: int | None
    tenant_id: int
    company_code: str
    facility_code: str
    warehouse_code: str
    section_code: str
    activity_code: str
    period_type: str
    period_start: object

    def key(self) -> tuple:
        return tuple(getattr(self, c) for c in KEY_COLUMNS)

    def group(self) -> tuple:
        return tuple(getattr(self, c) for c in GROUP_COLUMNS)


def natural_key(row) -> tuple:
    return tuple(getattr(row, c) for c in KEY_COLUMNS)


def _scopes_meet(a: str, b: str) -> bool:
    return a == b or a == "" or b == ""


def _clash(a, b) -> bool:
    return (_scopes_meet(a.section_code, b.section_code)
            and periods.overlaps(a.period_type, a.period_start, b.period_type, b.period_start))


def _describe(row) -> str:
    """'Oct 2026 budget (month, whole warehouse)', 'w/c 12 Oct 2026 budget (week, section 03)'."""
    where = f"section {row.section_code}" if row.section_code else "whole warehouse"
    return f"{periods.label(row.period_type, row.period_start)} budget ({row.period_type}, {where})"


async def validate(db: AsyncSession, rows: list[Candidate], *, editing_id: str | None = None) -> list[Problem]:
    problems: list[Problem] = []

    known_activities = {a for a, in (await db.execute(select(BudgetActivity.code))).all()}
    companies = {(t, c) for t, c in (await db.execute(
        select(TenantCompany.tenant_id, TenantCompany.company_code))).all()}
    for r in rows:
        if r.activity_code not in known_activities:
            problems.append(Problem(row_index=r.index, field="activity_code",
                                    message=f"unknown activity {r.activity_code!r}; add it under Budgets > Activities first"))
        if (r.tenant_id, r.company_code) not in companies:
            problems.append(Problem(row_index=r.index, field="company_code",
                                    message=f"company {r.company_code!r} is not registered for tenant {r.tenant_id}"))

    # Duplicate keys inside the request.
    seen: dict[tuple, Candidate] = {}
    for r in rows:
        if r.key() in seen:
            problems.append(Problem(row_index=r.index, field="period_start",
                                    message=f"the same budget appears twice in this upload "
                                            f"(also row {seen[r.key()].index})"))
        else:
            seen[r.key()] = r

    by_group: dict[tuple, list[Candidate]] = defaultdict(list)
    for r in seen.values():
        by_group[r.group()].append(r)

    for group, cands in by_group.items():
        existing = (await db.execute(select(Budget).where(
            *(getattr(Budget, c) == v for c, v in zip(GROUP_COLUMNS, group)),
            Budget.deleted_at.is_(None)))).scalars().all()
        incoming_keys = {c.key() for c in cands}
        for c in cands:
            for e in existing:
                if e.id == editing_id or natural_key(e) == c.key():
                    continue          # the row being edited, or the one this upserts
                if natural_key(e) in incoming_keys:
                    continue          # replaced in the same request; checked below
                if _clash(c, e):
                    problems.append(Problem(
                        row_index=c.index, field="period_start", conflicts_with=e.id,
                        message=f"overlaps the existing {_describe(e)}; the two would be "
                                f"counted twice"))
        for i, a in enumerate(cands):
            for b in cands[i + 1:]:
                if _clash(a, b):
                    problems.append(Problem(
                        row_index=b.index, field="period_start",
                        message=f"overlaps row {a.index} of this upload, the {_describe(a)}; "
                                f"the two would be counted twice"))
    return problems


def candidate(index: int | None, tenant_id: int, data) -> Candidate:
    return Candidate(index=index, tenant_id=tenant_id, company_code=data.company_code,
                     facility_code=data.facility_code, warehouse_code=data.warehouse_code,
                     section_code=data.section_code, activity_code=data.activity_code,
                     period_type=data.period_type, period_start=data.period_start)
