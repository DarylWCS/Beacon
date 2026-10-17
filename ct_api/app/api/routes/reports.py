"""Reports: stored, parameterised queries behind Beacon table cards (app/reports).

Saving a report runs it once for no rows to learn its output columns, so a definition
that ClickHouse or the guard would refuse is a 422 at save time rather than a broken
card later.
"""
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.ch_ai import get_ch_ai_query
from app.atlas.deps import current_user
from app.db import get_db
from app.models.atlas import Card
from app.models.report import Report
from app.reports import service
from app.schemas.report import (
    OptionsRequest, PreviewRequest, ReportCreate, ReportResponse, ReportUpdate, RunRequest,
    RunResponse,
)

router = APIRouter(prefix="/reports", tags=["reports"])


def _sort(req) -> dict | None:
    return req.sort.model_dump() if req.sort else None


@router.get("", response_model=list[ReportResponse])
async def list_reports(db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    rows = (await db.execute(select(Report).where(service.visible_to(owner))
                             .order_by(Report.category, Report.name))).scalars().all()
    return rows


@router.get("/{report_id}", response_model=ReportResponse)
async def get_report(report_id: str, db: AsyncSession = Depends(get_db),
                     owner: str = Depends(current_user)):
    return await service.get_visible(db, report_id, owner)


@router.post("", response_model=ReportResponse, status_code=201)
async def create_report(data: ReportCreate, db: AsyncSession = Depends(get_db),
                        owner: str = Depends(current_user), ch=Depends(get_ch_ai_query)):
    if await db.get(Report, data.id):
        raise HTTPException(409, f"A report with id {data.id!r} already exists")
    body = data.model_dump()
    body["columns"] = await service.describe(db, ch, data.sql, body["params"], body["columns"])
    report = Report(**body, owner=owner)
    db.add(report)
    await db.commit()
    await db.refresh(report)
    return report


@router.put("/{report_id}", response_model=ReportResponse)
async def update_report(report_id: str, data: ReportUpdate, db: AsyncSession = Depends(get_db),
                        owner: str = Depends(current_user), ch=Depends(get_ch_ai_query)):
    report = await service.get_visible(db, report_id, owner)
    body = data.model_dump()
    body["columns"] = await service.describe(db, ch, data.sql, body["params"], body["columns"])
    for k, v in body.items():
        setattr(report, k, v)
    await db.commit()
    await db.refresh(report)
    return report


@router.delete("/{report_id}", status_code=204)
async def delete_report(report_id: str, db: AsyncSession = Depends(get_db),
                        owner: str = Depends(current_user)):
    report = await service.get_visible(db, report_id, owner)
    # JSON columns are not portably queryable, so the binding is checked in Python.
    bound = [c for c in (await db.execute(select(Card).where(Card.report_binding.is_not(None))))
             .scalars().all() if (c.report_binding or {}).get("report_id") == report_id]
    if bound:
        raise HTTPException(409, f"{len(bound)} card(s) show this report "
                                 f"({', '.join(c.title for c in bound[:5])}). "
                                 f"Disconnect them first.")
    await db.delete(report)
    await db.commit()


@router.post("/preview", response_model=RunResponse)
async def preview_report(req: PreviewRequest, db: AsyncSession = Depends(get_db),
                         ch=Depends(get_ch_ai_query)):
    """Test-run a definition before it is saved."""
    definition = req.report.model_copy()
    if not definition.columns:
        definition.columns = await service.describe(db, ch, definition.sql,
                                                    [p.model_dump() for p in definition.params])
    return await service.run(db, ch, definition, req.params, _sort(req), req.offset, req.limit,
                             req.as_of)


@router.post("/{report_id}/run", response_model=RunResponse)
async def run_report(report_id: str, req: RunRequest, db: AsyncSession = Depends(get_db),
                     owner: str = Depends(current_user), ch=Depends(get_ch_ai_query)):
    report = await service.get_visible(db, report_id, owner)
    return await service.run(db, ch, report, req.params, _sort(req), req.offset, req.limit,
                             req.as_of, rag_column=req.rag_column, only=req.only)


@router.post("/{report_id}/export")
async def export_report(report_id: str, req: RunRequest, db: AsyncSession = Depends(get_db),
                        owner: str = Depends(current_user), ch=Depends(get_ch_ai_query)):
    report = await service.get_visible(db, report_id, owner)
    text, truncated = await service.export_csv(db, ch, report, req.params, _sort(req), req.as_of)
    headers = {"Content-Disposition": f'attachment; filename="{report.id}.csv"'}
    if truncated:
        headers["X-Report-Truncated"] = str(service.EXPORT_MAX_ROWS)
    return Response(content=text, media_type="text/csv; charset=utf-8", headers=headers)


@router.post("/{report_id}/options/{param}")
async def report_options(report_id: str, param: str, req: OptionsRequest,
                         db: AsyncSession = Depends(get_db), owner: str = Depends(current_user),
                         ch=Depends(get_ch_ai_query)):
    report = await service.get_visible(db, report_id, owner)
    return {"values": await service.options(db, ch, report, param, req.params, req.as_of)}
