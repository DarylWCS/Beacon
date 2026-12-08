from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clickhouse import get_ch_query
from app.db import get_db
from app.metrics import builder as mb
from app.metrics.ch_builder import get_builder
from app.metrics.definition import METRIC_NUMBER_FIELDS, bump_version
from app.metrics.formula import FormulaError, referenced_accumulator_ids
from app.models.accumulator import Accumulator
from app.models.metric import Metric
from app.schemas.metric import MetricCreate, MetricResponse, MetricUpdate

router = APIRouter(prefix="/metrics", tags=["metrics"])


async def _validate_formula(db: AsyncSession, formula: str):
    try:
        ids = referenced_accumulator_ids(formula)
    except FormulaError as e:
        raise HTTPException(422, f"Invalid formula: {e}")
    if ids:
        rows = (await db.execute(select(Accumulator.id).where(Accumulator.id.in_(ids)))).scalars().all()
        missing = ids - set(rows)
        if missing:
            raise HTTPException(422, f"Formula references unknown accumulators: {sorted(missing)}")


async def _name_taken(db: AsyncSession, name: str, own_id: str) -> None:
    """Display names become Power BI measure names, so they are unique among metrics.
    A metric may share a measure's name; the DAX export suffixes the measure (Task 16)."""
    lowered = name.strip().lower()
    clash = (await db.execute(select(Metric.id).where(
        func.lower(Metric.display_name) == lowered, Metric.id != own_id))).first()
    if clash:
        raise HTTPException(409, f"The name {name!r} is already used by {clash[0]!r}. "
                                 f"Names must be unique.")


async def _measures_of(db: AsyncSession, metrics: list[Metric]) -> dict[str, Accumulator]:
    ids: set[str] = set()
    for m in metrics:
        try:
            ids |= referenced_accumulator_ids(m.formula)
        except FormulaError:
            continue
    if not ids:
        return {}
    rows = (await db.execute(select(Accumulator).where(Accumulator.id.in_(ids)))).scalars().all()
    return {a.id: a for a in rows}


_LEVEL_ORDER = ("1m", "15m", "1h", "1d")


def _response(m: Metric, measures: dict[str, Accumulator], rebuilt: list[str] | None = None) -> MetricResponse:
    """Breakdowns a card may use are the conformed names every measure shares; the detail
    level is the coarsest among the measures (a card cannot be finer than any of them)."""
    r = MetricResponse.model_validate(m)
    try:
        ids = referenced_accumulator_ids(m.formula)
    except FormulaError:
        ids = set()
    accs = [measures[i] for i in ids if i in measures]
    if accs and len(accs) == len(ids):
        from app.metrics.definition import breakdown_names
        shared: set[str] | None = None
        for a in accs:
            names = breakdown_names(a.group_by, slug_fields=a.source_kind == "event")
            shared = names if shared is None else shared & names
        r.breakdowns = sorted(shared or set())
        r.detail_level = max((a.detail_level for a in accs), key=_LEVEL_ORDER.index)
    r.rebuilt_measures = rebuilt or []
    return r


def _dump(data) -> dict:
    dump = data.model_dump(exclude_unset=True)
    if "thresholds" in dump:
        dump["thresholds"] = data.thresholds.model_dump() if data.thresholds else None
    if "company_thresholds" in dump:
        dump["company_thresholds"] = [t.model_dump() for t in data.company_thresholds or []]
    if "benchmarks" in dump and data.benchmarks is not None:
        dump["benchmarks"] = [b.model_dump() for b in data.benchmarks]
    return dump


async def _companies_exist(db: AsyncSession, rows) -> None:
    """Company thresholds must name a company the tenant registry knows (a typo would
    otherwise be a rule that never applies)."""
    from app.models.tenant import TenantCompany
    for t in rows or []:
        if await db.get(TenantCompany, (t.tenant_id, t.company_code)) is None:
            raise HTTPException(422, f"company {t.company_code!r} is not a company of tenant {t.tenant_id}; "
                                     f"add it under /api/v1/tenants/{t.tenant_id}/companies first")


@router.get("", response_model=list[MetricResponse])
async def list_metrics(db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(Metric).order_by(Metric.created_at))).scalars().all()
    measures = await _measures_of(db, rows)
    return [_response(m, measures) for m in rows]


@router.post("/resync")
async def resync(db: AsyncSession = Depends(get_db), builder=Depends(get_builder)):
    """Write the threshold and metric rows into ct_plan now, and say what happened.

    Every metric and measure save does this already (app/metrics/catalog.regenerate).
    This is the retry after a failed push, and the way to fill a new or restored server.
    `written` is false with `unchanged` true when ClickHouse already holds the set.
    """
    from app.metrics import support_sync
    return await support_sync.resync(db, builder)


async def _dax(db: AsyncSession, metrics: list[Metric]) -> str:
    from app.metrics.dax import export_dax
    from app.metrics.tz import ZoneError, tenant_tz
    try:
        tz = await tenant_tz(db)
    except ZoneError as e:
        raise HTTPException(500, f"Tenant time zone: {e}")
    measures = list((await _measures_of(db, metrics)).values())
    return export_dax(metrics, measures, tz)


@router.get("/export/powerbi.dax", response_class=PlainTextResponse)
async def export_powerbi(db: AsyncSession = Depends(get_db)):
    """Every metric and the measures it uses, as DAX measures for a Power BI model."""
    metrics = list((await db.execute(select(Metric).order_by(Metric.id))).scalars().all())
    return PlainTextResponse(await _dax(db, metrics), headers={
        "Content-Disposition": 'attachment; filename="control-tower-metrics.dax"'})


@router.get("/{metric_id}/dax", response_class=PlainTextResponse)
async def metric_dax(metric_id: str, db: AsyncSession = Depends(get_db)):
    """One metric and its measures, for the metric form's read-only DAX box."""
    m = (await db.execute(select(Metric).where(Metric.id == metric_id))).scalar_one_or_none()
    if not m:
        raise HTTPException(404, "Metric not found")
    return await _dax(db, [m])


@router.get("/{metric_id}", response_model=MetricResponse)
async def get_metric(metric_id: str, db: AsyncSession = Depends(get_db)):
    m = (await db.execute(select(Metric).where(Metric.id == metric_id))).scalar_one_or_none()
    if not m:
        raise HTTPException(404, "Metric not found")
    return _response(m, await _measures_of(db, [m]))


@router.post("", response_model=MetricResponse, status_code=201)
async def create_metric(data: MetricCreate, db: AsyncSession = Depends(get_db),
                        ch=Depends(get_ch_query), builder=Depends(get_builder)):
    await _validate_formula(db, data.formula)
    existing = (await db.execute(select(Metric).where(Metric.id == data.id))).scalar_one_or_none()
    if existing:
        raise HTTPException(409, f"A metric with id {data.id!r} already exists")
    await _name_taken(db, data.display_name, data.id)
    await _companies_exist(db, data.company_thresholds)
    before = await mb.referenced_measure_ids(db)
    m = Metric(**_dump(data))
    db.add(m)
    await db.commit()
    rebuilt = await mb.rebuild_changed_modes(db, builder, ch, before)
    await db.refresh(m)
    return _response(m, await _measures_of(db, [m]), rebuilt)


@router.put("/{metric_id}", response_model=MetricResponse)
async def update_metric(metric_id: str, data: MetricUpdate, db: AsyncSession = Depends(get_db),
                        ch=Depends(get_ch_query), builder=Depends(get_builder)):
    m = (await db.execute(select(Metric).where(Metric.id == metric_id))).scalar_one_or_none()
    if not m:
        raise HTTPException(404, "Metric not found")
    update_data = _dump(data)
    if "formula" in update_data:
        await _validate_formula(db, update_data["formula"])
    if update_data.get("display_name"):
        await _name_taken(db, update_data["display_name"], metric_id)
    if data.company_thresholds:
        await _companies_exist(db, data.company_thresholds)
    before = await mb.referenced_measure_ids(db)
    changed = {k for k, v in update_data.items() if getattr(m, k) != v}
    for key, value in update_data.items():
        setattr(m, key, value)
    bump_version(m, changed, METRIC_NUMBER_FIELDS)
    await db.commit()
    rebuilt = await mb.rebuild_changed_modes(db, builder, ch, before)
    await db.refresh(m)
    return _response(m, await _measures_of(db, [m]), rebuilt)


@router.delete("/{metric_id}", status_code=204)
async def delete_metric(metric_id: str, db: AsyncSession = Depends(get_db),
                        ch=Depends(get_ch_query), builder=Depends(get_builder)):
    m = (await db.execute(select(Metric).where(Metric.id == metric_id))).scalar_one_or_none()
    if not m:
        raise HTTPException(404, "Metric not found")
    before = await mb.referenced_measure_ids(db)
    await db.delete(m)
    await db.commit()
    await mb.rebuild_changed_modes(db, builder, ch, before)
