import { useId } from 'react'
import { gappedPath } from '../../lib/chartMath'

const INK = 'var(--data)'

export function Sparkline({
  values, w = 96, h = 30, color = INK, fill = true, strokeW = 1.75, fluid = false, overlay, dot,
}: {
  values: number[]
  w?: number
  h?: number
  color?: string
  fill?: boolean
  strokeW?: number
  /** Stretch to the container's width instead of drawing `w` pixels wide. */
  fluid?: boolean
  /** A second series (a target) drawn dashed in grey on the same scale; nulls are gaps. */
  overlay?: (number | null)[] | null
  /** The last point's colour, when it differs from the line (a KPI's RAG colour). */
  dot?: string
}) {
  const gid = 'sg' + useId().replace(/:/g, '')
  const width = fluid ? '100%' : w
  // A single point has no line to draw, and an empty series would index pts[-1] below.
  if (values.length < 2) return <svg width={width} height={h} aria-hidden="true" />
  const withOverlay = !!overlay && overlay.length === values.length && overlay.some((v) => v != null)
  const both = withOverlay ? [...values, ...overlay!.filter((v): v is number => v != null)] : values
  const max = Math.max(...both)
  const min = Math.min(...both)
  const rng = max - min || 1
  const toPts = (vs: number[]) => vs.map((v, i) => {
    const x = (i / (vs.length - 1)) * w
    const y = h - 3 - ((v - min) / rng) * (h - 6)
    return [x, y] as const
  })
  const path = (ps: (readonly [number, number])[]) => ps.map((p, i) => (i ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1)).join(' ')
  const pts = toPts(values)
  const d = path(pts)
  const od = withOverlay
    ? gappedPath(overlay!, (i) => (i / (values.length - 1)) * w, (v) => h - 3 - ((v - min) / rng) * (h - 6))
    : null
  const area = d + ` L ${w} ${h} L 0 ${h} Z`
  return (
    <svg width={width} height={h} viewBox={`0 0 ${w} ${h}`} preserveAspectRatio={fluid ? 'none' : undefined}
      style={{ display: 'block', overflow: 'visible' }}>
      <defs>
        <linearGradient id={gid} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor={color} stopOpacity="0.18" />
          <stop offset="1" stopColor={color} stopOpacity="0" />
        </linearGradient>
      </defs>
      {fill && <path d={area} fill={`url(#${gid})`} />}
      {od && <path data-testid="spark-target" d={od} fill="none" stroke="var(--gray-400)" strokeWidth={1.2}
        strokeDasharray="3 3" vectorEffect={fluid ? 'non-scaling-stroke' : undefined} />}
      <path d={d} fill="none" stroke={color} strokeWidth={strokeW} strokeLinecap="round" strokeLinejoin="round"
        vectorEffect={fluid ? 'non-scaling-stroke' : undefined} />
      <circle data-testid="spark-dot" cx={pts[pts.length - 1][0]} cy={pts[pts.length - 1][1]} r="2.5" fill={dot ?? color} />
    </svg>
  )
}
