import type { KpiData, LineData, BarData, DonutData, MetricValue } from '../types/card'
import { SERIES_COLORS } from '../components/charts/palette'
import { formatKpiValue } from './format'

export function metricValueToKpi(mv: MetricValue, good: 'up' | 'down' = 'up'): KpiData {
  return {
    value: mv.value === null || mv.value === undefined ? '–' : formatKpiValue(mv.value),
    unit: mv.unit,
    delta: mv.delta ?? 0,
    deltaLabel: mv.delta_label ?? '',
    spark: (mv.spark ?? []).map((x) => x ?? 0),
    good,
    foot: mv.display_name,
    rag: mv.rag ?? null,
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
  if (mv.partial_last_bucket && labels.length) {
    labels[labels.length - 1] = `${labels[labels.length - 1]} (so far)`
    tipLabels[tipLabels.length - 1] = `${tipLabels[tipLabels.length - 1]} (so far)`
  }
  if (mv.series) {
    return {
      labels,
      tipLabels,
      series: mv.series.map((s, i) => ({ name: s.name, values: s.values, color: SERIES_COLORS[i % SERIES_COLORS.length] })),
    }
  }
  return {
    labels,
    tipLabels,
    series: [{ name: mv.display_name, values: mv.spark ?? [], accent: true }],
  }
}

export function metricValueToBar(mv: MetricValue): BarData {
  return { labels: mv.groups?.labels ?? [], values: mv.groups?.values ?? [] }
}

export function metricValueToDonut(mv: MetricValue): DonutData {
  const labels = mv.groups?.labels ?? []
  const values = mv.groups?.values ?? []
  return { segments: labels.map((name, i) => ({ name, value: values[i] ?? 0 })) }
}
