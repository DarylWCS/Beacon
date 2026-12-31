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

/** The room a chart keeps on its left for the value labels ("$500K"), in px. */
export function axisWidth(labels: string[]): number {
  return Math.max(40, Math.max(0, ...labels.map((l) => l.length)) * 7.5 + 10)
}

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

const SEGMENTS = ['var(--data-strong)', ...[75, 48, 26, 12].map((p) => `color-mix(in srgb, var(--accent) ${p}%, #fff)`)]

/** A stacked segment's colour: its own, grey for "Other", else near-black at the bottom and
 *  then paler shades of the user's colour. */
export function segmentColor(s: { color?: string; other?: boolean }, i: number): string {
  if (s.color) return s.color
  if (s.other) return 'var(--seg-other)'
  return SEGMENTS[i % SEGMENTS.length]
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

/** A bar's outline, square where it starts and rounded where it ends: the right end of a
 *  bar drawn across, the top of an upright one. */
export function barPath(x: number, y: number, w: number, h: number, r: number, end: 'right' | 'top'): string {
  if (w <= 0 || h <= 0) return ''
  if (end === 'right') {
    const k = Math.min(r, h / 2, w)
    return `M${x} ${y}h${w - k}a${k} ${k} 0 0 1 ${k} ${k}v${h - 2 * k}a${k} ${k} 0 0 1 ${-k} ${k}h${k - w}z`
  }
  const k = Math.min(r, w / 2, h)
  return `M${x} ${y + h}v${k - h}a${k} ${k} 0 0 1 ${k} ${-k}h${w - 2 * k}a${k} ${k} 0 0 1 ${k} ${k}v${h - k}z`
}

/** The colours of a value measured against a threshold in a chart of many: only a breach is
 *  coloured. A row that is fine stays near-black, so the eye goes to the ones that are not. */
export const BREACH_BAR: Record<Rag, string> = { red: 'var(--neg-bar)', amber: 'var(--warn-bar)', green: 'var(--data-strong)' }
export const BREACH_TEXT: Record<Rag, string> = { red: 'var(--neg)', amber: 'var(--warn)', green: 'var(--text)' }
