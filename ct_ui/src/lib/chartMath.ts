import { SERIES_COLORS } from '../components/charts/palette'
import type { BulletData, Rag } from '../types/card'

/** Shared chart arithmetic (kept out of the component files for fast refresh). */

/** An SVG path through the points, broken at nulls: a target with unkeyed days is drawn
 *  as separate stretches, not dropped to zero. */
export function gappedPath(values: (number | null)[], x: (i: number) => number, y: (v: number) => number): string {
  let out = ''
  let pen = false
  values.forEach((v, i) => {
    if (v == null) { pen = false; return }
    out += `${pen ? 'L' : 'M'}${x(i).toFixed(1)} ${y(v).toFixed(1)} `
    pen = true
  })
  return out.trim()
}

/** Poor to good. Greys, not red-amber-green: only the value bar carries the RAG colour. */
export const BAND_FILLS = ['var(--band-poor)', 'var(--band-mid)', 'var(--band-good)']

export function niceMax(v: number): number {
  if (!(v > 0)) return 1
  const pow = Math.pow(10, Math.floor(Math.log10(v)))
  const n = v / pow
  const step = n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10
  return step * pow
}

/** Bars in the requested order, keeping each bar's label and colour with it. */
export function sortBars(labels: string[], values: number[], rag: (Rag | null)[] | undefined,
  sort: 'desc' | 'asc' | 'none' = 'none') {
  const rows = labels.map((label, i) => ({ label, value: values[i] ?? 0, rag: rag?.[i] ?? null }))
  if (sort === 'desc') rows.sort((a, b) => b.value - a.value)
  if (sort === 'asc') rows.sort((a, b) => a.value - b.value)
  return rows
}

/** The one scale every row shares: 1.1 x the largest value or target, unless set. */
export function bulletMax(data: BulletData): number {
  if (data.max && data.max > 0) return data.max
  const top = Math.max(0, ...data.rows.flatMap((r) => [r.value, r.target ?? 0, ...(r.bands ?? [])]))
  return top > 0 ? top * 1.1 : 1
}

/** The band segments of a row, poor to good, as [from, to] on the scale. */
export function bandSegments(bands: number[] | undefined, max: number, lowerIsBetter = false) {
  const edges = [...(bands ?? [])].filter((b) => b > 0 && b < max).sort((a, b) => a - b).slice(0, 2)
  if (!edges.length) return []
  const bounds = [0, ...edges, max]
  const segs = bounds.slice(0, -1).map((from, i) => ({ from, to: bounds[i + 1] }))
  // higher is better: the top band is good; lower is better: the bottom one is
  const fills = lowerIsBetter ? [...BAND_FILLS].reverse() : BAND_FILLS
  const offset = BAND_FILLS.length - segs.length
  return segs.map((s, i) => ({ ...s, fill: lowerIsBetter ? fills[i] : fills[i + offset] }))
}

/** A heatmap cell's opacity: 8% at the low end of the range to 100% at the high end, the
 *  other way round when lower is better. */
export function heatLevel(v: number, lo: number, hi: number, lowerIsBetter = false): number {
  const t = hi > lo ? (v - lo) / (hi - lo) : 1
  return 0.08 + 0.92 * (lowerIsBetter ? 1 - t : t)
}

/** A stacked segment's colour: its own, grey for "Other", else the series palette. */
export function segmentColor(s: { color?: string; other?: boolean }, i: number): string {
  if (s.color) return s.color
  if (s.other) return 'var(--gray-300)'
  return SERIES_COLORS[i % SERIES_COLORS.length]
}

/** A waterfall's bars: a delta floats from the running total to the total plus it, a
 *  total stands on zero and resets the running total to its own value. */
export function waterfallBars(steps: { name: string; value: number; kind: 'delta' | 'total' }[]) {
  let running = 0
  return steps.map((s) => {
    if (s.kind === 'total') {
      running = s.value
      return { ...s, from: 0, to: s.value }
    }
    const from = running
    running += s.value
    return { ...s, from, to: running }
  })
}

/** Bar sparkline geometry: one bar per point with a 1px gap, on a scale that always
 *  includes zero, bars standing on (or hanging from) the zero line. */
export function sparkBarRects(values: number[], w: number, h: number) {
  const lo = Math.min(0, ...values)
  const hi = Math.max(0, ...values)
  const rng = hi - lo || 1
  const y = (v: number) => 1 + (1 - (v - lo) / rng) * (h - 2)
  const zero = y(0)
  const slot = w / values.length
  const bw = Math.max(1, slot - 1)
  return {
    zero,
    bars: values.map((v, i) => {
      const top = Math.min(y(v), zero)
      // a zero point still shows a hairline, so a gap reads as a gap and a zero as a zero
      return { x: i * slot, y: top, w: bw, h: Math.max(v === 0 ? 0.75 : 1, Math.abs(y(v) - zero)) }
    }),
  }
}
