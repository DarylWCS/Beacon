import type { KpiData, LineData, BarData, BulletData, DonutData, HeatmapData, MetricBinding, MetricValue, StackedBarData } from '../types/card'
import { SERIES_COLORS } from '../components/charts/palette'
import { formatKpiValue } from './format'

export function metricValueToKpi(mv: MetricValue, good: 'up' | 'down' = 'up',
  binding?: Pick<MetricBinding, 'variant' | 'show'>): KpiData {
  const progress = binding?.variant === 'value'
  return {
    value: mv.value === null || mv.value === undefined ? '–' : formatKpiValue(mv.value),
    unit: mv.unit,
    delta: mv.delta ?? 0,
    deltaLabel: mv.delta_label ?? '',
    spark: (mv.spark ?? []).map((x) => x ?? 0),
    good,
    foot: mv.display_name,
    rag: mv.rag ?? null,
    asOf: mv.as_of ?? null,
    stale: Boolean(mv.stale),
    ...(mv.target != null ? {
      target: mv.target, variance: mv.variance ?? null, variancePct: mv.variance_pct ?? null,
      targetLabel: mv.target_label ?? 'Target', targetSpark: mv.target_series ?? null,
    } : {}),
    ...(mv.target_note ? { targetNote: mv.target_note } : {}),
    ...(progress ? {
      variant: 'value' as const, show: binding?.show ?? 'percent', raw: mv.value ?? null,
      target: mv.target ?? null, targetFull: mv.target_full ?? null,
      targetLabel: mv.target_label ?? null,
    } : {}),
  }
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']

/** Wall-clock parts of a zone-less ISO bucket label ("2026-10-05T14:00:00"), read as
 *  written: these are already warehouse-local, so no Date time-zone conversion. */
function parts(iso: string) {
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2}))?/.exec(iso)
  if (!m) return null
  const [y, mo, d] = [Number(m[1]), Number(m[2]), Number(m[3])]
  return { y, mo, d, hm: m[4] ? `${m[4]}:${m[5]}` : '00:00', dow: DAYS[new Date(Date.UTC(y, mo - 1, d)).getUTCDay()] }
}

/** Short x-axis labels and full tooltip labels for a metric's buckets. Daily and weekly
 *  buckets show the day of the month, with the month where it starts or changes; finer
 *  buckets show the time, with the date where the day changes; monthly ones the month. */
export function bucketLabels(isos: string[], bucket = ''): { axis: string[]; tip: string[] } {
  const unit = bucket.slice(-1)
  const axis: string[] = []
  const tip: string[] = []
  let prev: ReturnType<typeof parts> = null
  for (const iso of isos) {
    const p = parts(iso)
    if (!p) { axis.push(iso); tip.push(iso); continue }
    const mon = MONTHS[p.mo - 1]
    if (unit === 'M') {
      axis.push(!prev || prev.y !== p.y ? `${mon} ${String(p.y).slice(2)}` : mon)
      tip.push(`${mon} ${p.y}`)
    } else if (unit === 'm' || unit === 'h') {
      const newDay = !prev || prev.d !== p.d || prev.mo !== p.mo
      axis.push(newDay && p.hm === '00:00' ? `${p.d} ${mon}` : p.hm)
      tip.push(`${p.dow} ${p.d} ${mon} ${p.hm}`)
    } else {
      axis.push(!prev || prev.mo !== p.mo ? `${p.d} ${mon}` : String(p.d))
      tip.push(`${p.dow} ${p.d} ${mon}`)
    }
    prev = p
  }
  return { axis, tip }
}

export function metricValueToLine(mv: MetricValue, bucket?: string): LineData {
  const { axis: labels, tip: tipLabels } = bucketLabels(mv.bucket_labels ?? [], bucket)
  // The window includes the bucket in progress; say so rather than let it read as a drop.
  const partial = mv.partial_last_bucket && labels.length ? { partialLast: true } : {}
  if (mv.partial_last_bucket && labels.length) {
    labels[labels.length - 1] = `${labels[labels.length - 1]} (so far)`
    tipLabels[tipLabels.length - 1] = `${tipLabels[tipLabels.length - 1]} (so far)`
  }
  if (mv.series) {
    return {
      labels,
      tipLabels,
      ...partial,
      series: mv.series.map((s, i) => ({ name: s.name, values: s.values, color: SERIES_COLORS[i % SERIES_COLORS.length] })),
    }
  }
  const series: LineData['series'] = [{ name: mv.display_name, values: mv.spark ?? [], accent: true }]
  if (mv.target_series?.length) {
    series.push({ name: mv.target_label ?? 'Target', values: mv.target_series, role: 'target' })
  }
  if (mv.series_ly?.length) series.push({ name: 'Last year', values: mv.series_ly, role: 'previous' })
  return { labels, tipLabels, series, ...partial }
}

/** The binding says how a bar is drawn: across and sorted when saved from the dialog;
 *  a card saved before those existed has neither, and stays vertical and unsorted. */
export function metricValueToBar(mv: MetricValue, b?: Pick<MetricBinding, 'horizontal' | 'sort'>): BarData {
  const out: BarData = { labels: mv.groups?.labels ?? [], values: mv.groups?.values ?? [] }
  if (b?.horizontal) out.horizontal = true
  if (b?.sort) out.sort = b.sort
  if (mv.groups?.rag?.some((r) => r)) out.rag = mv.groups.rag
  if (mv.target != null) out.target = mv.target
  return out
}

/** One row per group (or one row for the whole metric), bands from its thresholds. */
export function metricValueToBullet(mv: MetricValue, good: 'up' | 'down' = 'up'): BulletData {
  const bands = mv.bands?.length ? mv.bands : undefined
  const rows = mv.groups
    ? mv.groups.labels.map((label, i) => ({
      label, value: mv.groups!.values[i] ?? 0, target: mv.groups!.target?.[i] ?? null,
      rag: mv.groups!.rag?.[i] ?? null, bands,
    }))
    : [{ label: mv.display_name, value: mv.value ?? 0, target: mv.target ?? null, rag: mv.rag ?? null, bands }]
  return { rows, unit: mv.unit, lowerIsBetter: good === 'down' }
}

export function metricValueToDonut(mv: MetricValue): DonutData {
  const labels = mv.groups?.labels ?? []
  const values = mv.groups?.values ?? []
  return { segments: labels.map((name, i) => ({ name, value: values[i] ?? 0 })) }
}

/** An hourly series pivoted into hour-of-day rows x day columns. Hours with no data on
 *  any day are dropped, so the rows are the working hours; a bucket without rows (has_data
 *  false) is null, drawn hatched. Labels are read as written: warehouse-local. */
export function metricValueToHeatmap(mv: MetricValue, good: 'up' | 'down' = 'up'): HeatmapData {
  const isos = mv.bucket_labels ?? []
  const spark = mv.spark ?? []
  const has = mv.has_data ?? spark.map((v) => v !== 0)
  const dayKeys: string[] = []
  const dayLabel: Record<string, string> = {}
  const cell: Record<string, number | null> = {}
  const hoursWithData = new Set<string>()
  isos.forEach((iso, i) => {
    const p = parts(iso)
    if (!p) return
    const day = `${p.y}-${p.mo}-${p.d}`
    if (!(day in dayLabel)) { dayKeys.push(day); dayLabel[day] = `${p.dow} ${p.d}` }
    cell[`${p.hm}|${day}`] = has[i] ? spark[i] ?? 0 : null
    if (has[i]) hoursWithData.add(p.hm)
  })
  const rows = [...hoursWithData].sort()
  return {
    rows,
    cols: dayKeys.map((d) => dayLabel[d]),
    values: rows.map((hm) => dayKeys.map((d) => cell[`${hm}|${d}`] ?? null)),
    unit: mv.unit,
    lowerIsBetter: good === 'down',
    ...(mv.target != null ? { target: mv.target } : {}),
  }
}

/** The top groups plus "Other" per bucket (GET /values stack=true), one segment each. */
export function metricValueToStackedBar(mv: MetricValue, horizontal = false, bucket?: string): StackedBarData {
  const { axis } = bucketLabels(mv.bucket_labels ?? [], bucket)
  return {
    labels: axis,
    series: (mv.series ?? []).map((s) => ({ name: s.name, values: s.values, ...(s.other ? { other: true } : {}) })),
    unit: mv.unit,
    ...(horizontal ? { horizontal: true } : {}),
  }
}
