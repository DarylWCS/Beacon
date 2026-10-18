import { useEffect, useState } from 'react'
import { Modal } from '../ui/Modal'
import { Button } from '../ui/Button'
import { WINDOW_PRESETS, bucketFitsDetail, isValidCustomWindow } from '../../lib/windowPresets'
import { slugify } from '../../lib/slug'
import { groupableFields } from '../../lib/groupable'
import type { Card, MetricBinding, TargetSource } from '../../types/card'
import type { MetricSummary, NewMetric } from '../../api/metrics'
import type { AccumulatorSummary } from '../../api/accumulators'

const NEW = '__new__'

const CHART_TYPES = ['kpi', 'line', 'bar', 'bullet', 'heatmap', 'stacked_bar', 'donut'] as const
type ChartType = (typeof CHART_TYPES)[number]
const CHART_TYPE_LABELS: Record<ChartType, string> = {
  kpi: 'KPI', line: 'Line', bar: 'Bar', bullet: 'Bullet (actual vs target)', heatmap: 'Heatmap (hour × day)',
  stacked_bar: 'Stacked bar (composition)', donut: 'Donut',
}
/** A heatmap is hour of day x day: hourly buckets over whole days. */
const HEATMAP_PRESETS = [
  { label: 'Last 7d · hourly', window: '7d', bucket: '1h' },
  { label: 'Last 14d · hourly', window: '14d', bucket: '1h' },
]
/** Donut is no longer offered; a card that already is one can still be re-bound. */
const offeredTypes = (current: string) => CHART_TYPES.filter((t) => t !== 'donut' || current === 'donut')

type TargetKind = 'none' | TargetSource['kind']
const DETAIL_ORDER = ['1m', '15m', '1h', '1d']
/** Whether a metric at `detail` can be read at `bucket` (a daily budget cannot be hourly). */
function fitsBucket(detail: string | null | undefined, bucket: string): boolean {
  return bucketFitsDetail(bucket, detail ?? null) || !DETAIL_ORDER.includes(detail ?? '')
}

type FilterRow = { breakdown: string; value: string }

/** One filter: a breakdown and a value, the value suggested from what the data holds. */
function FilterRowEditor({
  row, index, options, metricId, loadValues, field, onChange, onRemove,
}: {
  row: FilterRow
  index: number
  options: string[]
  metricId: string
  loadValues?: (metricId: string, breakdown: string) => Promise<string[]>
  field: React.CSSProperties
  onChange: (r: FilterRow) => void
  onRemove: () => void
}) {
  const [values, setValues] = useState<string[]>([])
  useEffect(() => {
    setValues([])
    if (!loadValues || !metricId || !row.breakdown) return
    let live = true
    loadValues(metricId, row.breakdown).then((v) => { if (live) setValues(v) }).catch(() => {})
    return () => { live = false }
  }, [loadValues, metricId, row.breakdown])
  const listId = `bm-filter-values-${index}`
  return (
    <div style={{ display: 'flex', gap: 8, marginBottom: 8, alignItems: 'center' }}>
      <select aria-label={`Filter ${index + 1} dimension`} style={field} value={row.breakdown}
        onChange={(e) => onChange({ breakdown: e.target.value, value: '' })}>
        <option value="" disabled>Dimension…</option>
        {options.map((f) => <option key={f} value={f}>{f}</option>)}
      </select>
      <span style={{ color: 'var(--text-faint)', fontSize: 13 }}>=</span>
      <input aria-label={`Filter ${index + 1} value`} style={field} value={row.value} list={listId}
        placeholder="value" disabled={!row.breakdown}
        onChange={(e) => onChange({ ...row, value: e.target.value })} />
      <datalist id={listId}>{values.map((v) => <option key={v} value={v} />)}</datalist>
      <Button size="sm" variant="outline" aria-label={`Remove filter ${index + 1}`} onClick={onRemove}>✕</Button>
    </div>
  )
}

export function BindMetricDialog({
  card, metrics, accumulators, eventTypeFields, onSubmit, onCreateMetric, onClose, busy = false, error = null,
  loadDimensionValues,
}: {
  card: Card
  metrics: MetricSummary[]
  accumulators: AccumulatorSummary[]
  eventTypeFields: Record<string, string[]>
  onSubmit: (p: { type: string; title: string; binding: MetricBinding }) => void
  onCreateMetric: (m: NewMetric) => Promise<MetricSummary>
  onClose: () => void
  busy?: boolean
  error?: string | null
  /** Suggests values for a filter; without it the value is typed freely. */
  loadDimensionValues?: (metricId: string, breakdown: string) => Promise<string[]>
}) {
  const existing = card.metric_binding ?? null
  const [extraMetrics, setExtraMetrics] = useState<MetricSummary[]>([])
  const allMetrics = [...metrics, ...extraMetrics]
  const [metricId, setMetricId] = useState(existing?.metric_id ?? '')
  const [title, setTitle] = useState(card.title)
  const [good, setGood] = useState<'up' | 'down'>(existing?.good ?? 'up')
  const [preset, setPreset] = useState(
    existing
      ? (WINDOW_PRESETS.find((p) => p.window === existing.window && p.bucket === existing.bucket)?.window ?? 'custom')
      : WINDOW_PRESETS[0].window,
  )
  const [cw, setCw] = useState(existing?.window ?? '12h')
  const [cb, setCb] = useState(existing?.bucket ?? '1h')
  const [groupBy, setGroupBy] = useState(existing?.group_by ?? '')
  const [filters, setFilters] = useState<FilterRow[]>(
    Object.entries(existing?.filters ?? {}).map(([breakdown, value]) => ({ breakdown, value })),
  )

  const [followBoard, setFollowBoard] = useState(!existing?.ignore_board)
  const [targetKind, setTargetKind] = useState<TargetKind>(existing?.target?.kind ?? 'none')
  const [targetMetric, setTargetMetric] = useState(existing?.target?.kind === 'metric' ? existing.target.metric_id : '')
  const [targetValue, setTargetValue] = useState(existing?.target?.kind === 'value' ? String(existing.target.value) : '')
  // A bar saved from here is drawn across and sorted unless the card says otherwise.
  const [horizontal, setHorizontal] = useState(existing?.horizontal ?? true)
  const [sort, setSort] = useState<'desc' | 'asc' | 'none'>(existing?.sort ?? 'desc')
  // A stacked bar's x axis is usually time, so it stands up unless asked otherwise.
  const [stackAcross, setStackAcross] = useState(card.type === 'stacked_bar' && !!existing?.horizontal)
  const [compareLy, setCompareLy] = useState(!!existing?.compare_last_year)
  // A kpi's style: the trend tile, or the progress card against a plan (KPI value card).
  const [kpiStyle, setKpiStyle] = useState<'trend' | 'value'>(existing?.variant === 'value' ? 'value' : 'trend')
  const [showAs, setShowAs] = useState<'percent' | 'value'>(existing?.show ?? 'percent')

  const [chartType, setChartType] = useState<ChartType>(
    (CHART_TYPES as readonly string[]).includes(card.type) ? (card.type as ChartType) : 'kpi',
  )

  // inline-create state
  const [newName, setNewName] = useState('')
  const [newFormula, setNewFormula] = useState('')
  const [newUnit, setNewUnit] = useState('')
  const [createErr, setCreateErr] = useState<string | null>(null)
  const [creating, setCreating] = useState(false)

  const isNew = metricId === NEW
  const isHeatmap = chartType === 'heatmap'
  const isCustom = preset === 'custom' && !isHeatmap
  const detailLevel = allMetrics.find((mm) => mm.id === metricId)?.detail_level ?? null
  const presets = (isHeatmap ? HEATMAP_PRESETS : WINDOW_PRESETS).filter((p) => bucketFitsDetail(p.bucket, detailLevel))
  const hiddenPresets = WINDOW_PRESETS.length - presets.length
  const customOk = !isCustom || (isValidCustomWindow(cw, cb) && bucketFitsDetail(cb, detailLevel))
  const needsGroup = chartType === 'bar' || chartType === 'donut' || chartType === 'stacked_bar'
  // A line may split into one line per group, and a bullet into one row per group.
  const canGroup = needsGroup || chartType === 'line' || chartType === 'bullet'
  const selectedMetric = allMetrics.find((mm) => mm.id === metricId)
  // The API lists the breakdowns every measure of the metric shares; an older API does
  // not, so fall back to the event-field intersection worked out here.
  const breakdowns = selectedMetric
    ? (selectedMetric.breakdowns ?? groupableFields(selectedMetric.formula, accumulators, eventTypeFields))
    : []
  const filtered = new Set(filters.map((f) => f.breakdown).filter(Boolean))
  // Splitting by a dimension that is pinned to one value would draw a single group.
  const groupOptions = canGroup ? breakdowns.filter((b) => !filtered.has(b)) : []
  const filtersOk = filters.every((f) => f.breakdown !== '' && f.value.trim() !== '' && breakdowns.includes(f.breakdown))
    && filtered.size === filters.length
  const groupOk = groupBy === '' ? !needsGroup : groupOptions.includes(groupBy)
  const resolvedBucket = isCustom ? cb : (presets.find((p) => p.window === preset)?.bucket ?? presets[0]?.bucket ?? '1h')
  const canTarget = chartType !== 'donut' && chartType !== 'stacked_bar'
  const hasGreen = !!selectedMetric?.thresholds?.green?.trim()
  const targetChoice = allMetrics.find((mm) => mm.id === targetMetric)
  const targetTooCoarse = targetKind === 'metric' && !!targetChoice && !fitsBucket(targetChoice.detail_level, resolvedBucket)
  const progress = chartType === 'kpi' && kpiStyle === 'value'
  const targetOk = !canTarget || (targetKind === 'none' && !progress) || targetKind === 'threshold'
    || (targetKind === 'metric' && targetMetric !== '')
    || (targetKind === 'value' && targetValue.trim() !== '' && Number.isFinite(Number(targetValue)))
  const canConnect = !isNew && metricId !== '' && customOk && !busy && filtersOk && (!canGroup || groupOk) && targetOk

  function selectMetric(id: string) {
    setMetricId(id)
    setGroupBy('')
    setFilters([])
    const m = allMetrics.find((x) => x.id === id)
    if (m) setTitle(m.display_name)
  }

  async function doCreate() {
    setCreateErr(null)
    setCreating(true)
    try {
      const m = await onCreateMetric({
        id: slugify(newName), display_name: newName, formula: newFormula, unit: newUnit,
      })
      setExtraMetrics((prev) => [...prev, m])
      setMetricId(m.id)
      setGroupBy('')
      setFilters([])
      setTitle(m.display_name)
      setNewName('')
      setNewFormula('')
      setNewUnit('')
    } catch (e) {
      setCreateErr(e instanceof Error ? e.message : 'Could not create metric')
    } finally {
      setCreating(false)
    }
  }

  function connect() {
    const resolvedWindow = isCustom ? cw : (presets.some((p) => p.window === preset) ? preset : presets[0]?.window ?? preset)
    const binding: MetricBinding = { metric_id: metricId, window: resolvedWindow, bucket: resolvedBucket, good }
    if (canGroup && groupBy) binding.group_by = groupBy
    if (filters.length) binding.filters = Object.fromEntries(filters.map((f) => [f.breakdown, f.value.trim()]))
    if (!followBoard) binding.ignore_board = true
    if (canTarget && targetKind === 'metric') binding.target = { kind: 'metric', metric_id: targetMetric }
    if (canTarget && targetKind === 'threshold') binding.target = { kind: 'threshold' }
    if (canTarget && targetKind === 'value') binding.target = { kind: 'value', value: Number(targetValue) }
    if (chartType === 'bar') { binding.horizontal = horizontal; binding.sort = sort }
    if (chartType === 'stacked_bar' && stackAcross) binding.horizontal = true
    if (chartType === 'line' && compareLy) binding.compare_last_year = true
    if (progress) { binding.variant = 'value'; binding.show = showAs }
    onSubmit({ type: chartType, title, binding })
  }

  const label = { display: 'block', fontSize: 12, fontWeight: 600, color: 'var(--text-soft)', marginBottom: 4 }
  const field = { width: '100%', padding: '8px 10px', borderRadius: 8, border: '1px solid var(--border)', fontSize: 13 }
  const row = { marginBottom: 14 }

  return (
    <Modal open onClose={onClose} title="Connect to metric" subtitle={card.title}>
      <div style={{ minWidth: 360 }}>
        <div style={row}>
          <label style={label} htmlFor="bm-charttype">Chart type</label>
          <select id="bm-charttype" aria-label="Chart type" style={field} value={chartType}
            onChange={(e) => {
              const t = e.target.value as ChartType
              setChartType(t)
              setGroupBy('')
              if (t === 'heatmap') setPreset(HEATMAP_PRESETS[0].window)
            }}>
            {offeredTypes(card.type).map((t) => <option key={t} value={t}>{CHART_TYPE_LABELS[t]}</option>)}
          </select>
        </div>
        <div style={row}>
          <label style={label} htmlFor="bm-metric">Metric</label>
          <select id="bm-metric" aria-label="Metric" style={field} value={metricId}
            onChange={(e) => (e.target.value === NEW ? setMetricId(NEW) : selectMetric(e.target.value))}>
            <option value="" disabled>Choose a metric…</option>
            {allMetrics.map((m) => <option key={m.id} value={m.id}>{m.display_name}</option>)}
            <option value={NEW}>＋ Create new metric…</option>
          </select>
        </div>

        {isNew && (
          <div style={{ ...row, padding: 12, background: 'var(--accent-softer, #f3f6ff)', borderRadius: 10 }}>
            <div style={row}>
              <label style={label} htmlFor="bm-name">New metric name</label>
              <input id="bm-name" aria-label="New metric name" style={field} value={newName}
                onChange={(e) => setNewName(e.target.value)} />
            </div>
            <div style={row}>
              <label style={label} htmlFor="bm-formula">Formula</label>
              <input id="bm-formula" aria-label="Formula" style={field} value={newFormula}
                placeholder="e.g. weight_sum / qty_sum" onChange={(e) => setNewFormula(e.target.value)} />
              <div style={{ fontSize: 11, color: 'var(--text-faint)', marginTop: 5 }}>
                Accumulators: {accumulators.map((a) => a.id).join(', ') || '— none defined —'}
              </div>
            </div>
            <div style={row}>
              <label style={label} htmlFor="bm-unit">Unit</label>
              <input id="bm-unit" aria-label="Unit" style={field} value={newUnit}
                onChange={(e) => setNewUnit(e.target.value)} />
            </div>
            {createErr && <div style={{ color: 'var(--neg)', fontSize: 12, marginBottom: 8 }}>{createErr}</div>}
            <Button size="sm" disabled={creating || !newName || !newFormula} onClick={doCreate}>Create metric</Button>
          </div>
        )}

        <div style={row}>
          <label style={label} htmlFor="bm-window">Window</label>
          <select id="bm-window" aria-label="Window" style={field} value={preset}
            onChange={(e) => setPreset(e.target.value)}>
            {presets.map((p) => <option key={p.window} value={p.window}>{p.label}</option>)}
            {!isHeatmap && <option value="custom">Custom…</option>}
          </select>
          {hiddenPresets > 0 && (
            <div style={{ fontSize: 12, color: 'var(--text-faint)', marginTop: 4 }}>
              This metric is {detailLevel === '1d' ? 'daily' : `at ${detailLevel} detail`}; finer buckets are not available.
            </div>
          )}
        </div>

        {isCustom && (
          <div style={{ ...row, display: 'flex', gap: 10 }}>
            <input aria-label="Custom window" style={field} value={cw} placeholder="window e.g. 12h"
              onChange={(e) => setCw(e.target.value)} />
            <input aria-label="Custom bucket" style={field} value={cb} placeholder="bucket e.g. 1h"
              onChange={(e) => setCb(e.target.value)} />
          </div>
        )}
        {isCustom && !customOk && (
          <div style={{ color: 'var(--neg)', fontSize: 12, marginTop: -8, marginBottom: 12 }}>
            Window must be a positive multiple of the bucket (units m, h, d, w; or 1M with a window in months), and no finer than the metric's detail level.
          </div>
        )}

        {canGroup && (
          <div style={row}>
            <label style={label} htmlFor="bm-group">{needsGroup ? 'Group by' : chartType === 'bullet' ? 'One row per' : 'One line per'}</label>
            {groupOptions.length === 0 ? (
              <>
                <select id="bm-group" aria-label="Group by" style={field} value="" disabled>
                  <option value="">—</option>
                </select>
                <div style={{ fontSize: 12, color: 'var(--text-faint)', marginTop: 4 }}>No groupable fields for this metric.</div>
              </>
            ) : (
              <select id="bm-group" aria-label="Group by" style={field} value={groupBy}
                onChange={(e) => setGroupBy(e.target.value)}>
                {needsGroup
                  ? <option value="" disabled>Choose a dimension…</option>
                  : <option value="">{chartType === 'bullet' ? 'Nothing — a single row' : 'Nothing — a single line'}</option>}
                {groupOptions.map((f) => <option key={f} value={f}>{f}</option>)}
              </select>
            )}
          </div>
        )}

        {selectedMetric && breakdowns.length > 0 && (
          <div style={row}>
            <span style={label}>Filters</span>
            {filters.map((f, i) => (
              <FilterRowEditor key={i} row={f} index={i} metricId={metricId} field={field}
                options={breakdowns.filter((b) => b === f.breakdown || (!filtered.has(b) && b !== groupBy))}
                loadValues={loadDimensionValues}
                onChange={(r) => setFilters((prev) => prev.map((x, j) => (j === i ? r : x)))}
                onRemove={() => setFilters((prev) => prev.filter((_, j) => j !== i))} />
            ))}
            {filtered.size < breakdowns.length && (
              <Button size="sm" variant="outline"
                onClick={() => setFilters((prev) => [...prev, { breakdown: '', value: '' }])}>＋ Add filter</Button>
            )}
            {filters.length === 0 && (
              <div style={{ fontSize: 11, color: 'var(--text-faint)', marginTop: 5 }}>
                Optional: show the metric for one warehouse, section or other dimension only.
              </div>
            )}
          </div>
        )}

        {isHeatmap && (
          <div style={row}>
            <label style={label} htmlFor="bm-group">Group by</label>
            <select id="bm-group" aria-label="Group by" style={field} value="" disabled>
              <option value="">— (hour × day)</option>
            </select>
            <div style={{ fontSize: 12, color: 'var(--text-faint)', marginTop: 4 }}>
              A heatmap's two axes are time, so it cannot be grouped. Use a filter for one warehouse or section.
            </div>
          </div>
        )}

        {chartType === 'stacked_bar' && (
          <div style={row}>
            <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13, cursor: 'pointer' }}>
              <input type="checkbox" aria-label="Draw across" checked={stackAcross} onChange={(e) => setStackAcross(e.target.checked)} />
              Draw across
            </label>
            <div style={{ fontSize: 11, color: 'var(--text-faint)', marginTop: 4 }}>
              The five largest groups and Other. Only for a count or sum: a rate's groups do not add up.
            </div>
          </div>
        )}

        {chartType === 'line' && (
          <div style={row}>
            <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13, cursor: 'pointer' }}>
              <input type="checkbox" aria-label="Compare with last year" checked={compareLy} onChange={(e) => setCompareLy(e.target.checked)} />
              Compare with last year (the same window a year earlier, in light grey)
            </label>
          </div>
        )}

        {chartType === 'bar' && (
          <div style={{ ...row, display: 'flex', gap: 10 }}>
            <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13, cursor: 'pointer', flex: 1 }}>
              <input type="checkbox" aria-label="Draw across" checked={horizontal} onChange={(e) => setHorizontal(e.target.checked)} />
              Draw across (full labels)
            </label>
            <select aria-label="Sort" style={{ ...field, flex: 1 }} value={sort} onChange={(e) => setSort(e.target.value as typeof sort)}>
              <option value="desc">Largest first</option>
              <option value="asc">Smallest first</option>
              <option value="none">As returned</option>
            </select>
          </div>
        )}

        {chartType === 'kpi' && (
          <div style={{ ...row, display: 'flex', gap: 12 }}>
            <div style={{ flex: 1 }}>
              <label style={label} htmlFor="bm-kpistyle">Style</label>
              <select id="bm-kpistyle" aria-label="Style" style={field} value={kpiStyle}
                onChange={(e) => setKpiStyle(e.target.value as 'trend' | 'value')}>
                <option value="trend">Trend</option>
                <option value="value">Progress</option>
              </select>
            </div>
            {progress && (
              <div style={{ flex: 1 }}>
                <label style={label} htmlFor="bm-showas">Show as</label>
                <select id="bm-showas" aria-label="Show as" style={field} value={showAs}
                  onChange={(e) => setShowAs(e.target.value as 'percent' | 'value')}>
                  <option value="percent">Percent</option>
                  <option value="value">Value</option>
                </select>
              </div>
            )}
          </div>
        )}
        {progress && (
          <p style={{ fontSize: 12, color: 'var(--text-faint)', margin: '-6px 0 12px' }}>
            {targetKind === 'metric'
              ? "Compared with the plan so far today (the shift's elapsed share, from Parameters); thresholds read as a percentage of it."
              : 'A progress card needs a target. A plan or budget metric is compared with the plan so far today.'}
          </p>
        )}

        {canTarget && selectedMetric && (
          <div style={row}>
            <label style={label} htmlFor="bm-target">Target{progress ? ' (required)' : ''}</label>
            <select id="bm-target" aria-label="Target" style={field} value={targetKind}
              onChange={(e) => setTargetKind(e.target.value as TargetKind)}>
              <option value="none">None</option>
              <option value="metric">Another metric (a budget or plan)</option>
              <option value="threshold" disabled={!hasGreen}>The green threshold{hasGreen ? ` (${selectedMetric.thresholds!.green})` : ' — none set'}</option>
              <option value="value">A fixed number</option>
            </select>
            {targetKind === 'metric' && (
              <select aria-label="Target metric" style={{ ...field, marginTop: 8 }} value={targetMetric}
                onChange={(e) => setTargetMetric(e.target.value)}>
                <option value="" disabled>Choose the target metric…</option>
                {allMetrics.filter((mm) => mm.id !== metricId).map((mm) => <option key={mm.id} value={mm.id}>{mm.display_name}</option>)}
              </select>
            )}
            {targetKind === 'value' && (
              <input aria-label="Target value" type="number" style={{ ...field, marginTop: 8 }} value={targetValue}
                onChange={(e) => setTargetValue(e.target.value)} />
            )}
            {targetTooCoarse && (
              <div role="note" style={{ fontSize: 12, color: 'var(--warn)', marginTop: 4 }}>
                {targetChoice!.display_name} is {targetChoice!.detail_level === '1d' ? 'daily' : `at ${targetChoice!.detail_level} detail`}, so it
                cannot be read at this bucket; the card will show no target. Use a {targetChoice!.detail_level} bucket.
              </div>
            )}
          </div>
        )}

        <div style={row}>
          <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13, cursor: 'pointer' }}>
            <input type="checkbox" aria-label="Follow the board's variables" checked={followBoard}
              onChange={(e) => setFollowBoard(e.target.checked)} />
            Follow the board's variables (Date, Facility, …)
          </label>
          <div style={{ fontSize: 11, color: 'var(--text-faint)', marginTop: 4 }}>
            A filter or grouping set here wins over the board's value for that dimension.
          </div>
        </div>

        {chartType === 'kpi' && selectedMetric && selectedMetric.thresholds === null && (
          <div role="note" style={{ ...row, fontSize: 12, color: 'var(--warn)', background: 'var(--warn-soft)',
            padding: '8px 10px', borderRadius: 8 }}>
            This metric has no red / amber / green thresholds, so the value will not be coloured.
            Set them on the metric in ct-config (Metrics).
          </div>
        )}

        <div style={row}>
          <label style={label} htmlFor="bm-title">Title</label>
          <input id="bm-title" aria-label="Title" style={field} value={title}
            onChange={(e) => setTitle(e.target.value)} />
        </div>

        <div style={row}>
          <span style={label}>Good when</span>
          <div style={{ display: 'flex', gap: 8 }}>
            <Button size="sm" variant={good === 'up' ? 'primary' : 'outline'} onClick={() => setGood('up')}>↑ higher</Button>
            <Button size="sm" variant={good === 'down' ? 'primary' : 'outline'} onClick={() => setGood('down')}>↓ lower</Button>
          </div>
        </div>

        {error && <div style={{ color: 'var(--neg)', fontSize: 12, marginBottom: 10 }}>{error}</div>}

        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, marginTop: 6 }}>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button disabled={!canConnect} onClick={connect}>Connect</Button>
        </div>
      </div>
    </Modal>
  )
}
