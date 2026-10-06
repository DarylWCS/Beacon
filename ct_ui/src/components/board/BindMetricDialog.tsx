import { useState } from 'react'
import { Modal } from '../ui/Modal'
import { Button } from '../ui/Button'
import { WINDOW_PRESETS, bucketFitsDetail, isValidCustomWindow } from '../../lib/windowPresets'
import { slugify } from '../../lib/slug'
import { groupableFields } from '../../lib/groupable'
import type { Card, MetricBinding } from '../../types/card'
import type { MetricSummary, NewMetric } from '../../api/metrics'
import type { AccumulatorSummary } from '../../api/accumulators'

const NEW = '__new__'

const CHART_TYPES = ['kpi', 'line', 'bar', 'donut'] as const
type ChartType = (typeof CHART_TYPES)[number]
const CHART_TYPE_LABELS: Record<ChartType, string> = { kpi: 'KPI', line: 'Line', bar: 'Bar', donut: 'Donut' }

export function BindMetricDialog({
  card, metrics, accumulators, eventTypeFields, onSubmit, onCreateMetric, onClose, busy = false, error = null,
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
  const isCustom = preset === 'custom'
  const detailLevel = allMetrics.find((mm) => mm.id === metricId)?.detail_level ?? null
  const presets = WINDOW_PRESETS.filter((p) => bucketFitsDetail(p.bucket, detailLevel))
  const hiddenPresets = WINDOW_PRESETS.length - presets.length
  const customOk = !isCustom || (isValidCustomWindow(cw, cb) && bucketFitsDetail(cb, detailLevel))
  const needsGroup = chartType === 'bar' || chartType === 'donut'
  const selectedMetric = allMetrics.find((mm) => mm.id === metricId)
  // The API lists the breakdowns every measure of the metric shares; an older API does
  // not, so fall back to the event-field intersection worked out here.
  const groupOptions = needsGroup && selectedMetric
    ? (selectedMetric.breakdowns ?? groupableFields(selectedMetric.formula, accumulators, eventTypeFields))
    : []
  const canConnect = !isNew && metricId !== '' && customOk && !busy && (!needsGroup || (groupBy !== '' && groupOptions.includes(groupBy)))

  function selectMetric(id: string) {
    setMetricId(id)
    setGroupBy('')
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
    const resolvedWindow = isCustom ? cw : preset
    const resolvedBucket = isCustom ? cb : (presets.find((p) => p.window === preset)?.bucket ?? '1h')
    const binding: MetricBinding = { metric_id: metricId, window: resolvedWindow, bucket: resolvedBucket, good }
    if (needsGroup && groupBy) binding.group_by = groupBy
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
            onChange={(e) => { setChartType(e.target.value as ChartType); setGroupBy('') }}>
            {CHART_TYPES.map((t) => <option key={t} value={t}>{CHART_TYPE_LABELS[t]}</option>)}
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
            <option value="custom">Custom…</option>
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

        {needsGroup && (
          <div style={row}>
            <label style={label} htmlFor="bm-group">Group by</label>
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
                <option value="" disabled>Choose a dimension…</option>
                {groupOptions.map((f) => <option key={f} value={f}>{f}</option>)}
              </select>
            )}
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
