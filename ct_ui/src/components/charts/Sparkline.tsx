import { useId } from 'react'

const ACCENT = 'var(--accent)'

export function Sparkline({
  values, w = 96, h = 30, color = ACCENT, fill = true, strokeW = 1.75, fluid = false,
}: {
  values: number[]
  w?: number
  h?: number
  color?: string
  fill?: boolean
  strokeW?: number
  /** Stretch to the container's width instead of drawing `w` pixels wide. */
  fluid?: boolean
}) {
  const gid = 'sg' + useId().replace(/:/g, '')
  const width = fluid ? '100%' : w
  // A single point has no line to draw, and an empty series would index pts[-1] below.
  if (values.length < 2) return <svg width={width} height={h} aria-hidden="true" />
  const max = Math.max(...values)
  const min = Math.min(...values)
  const rng = max - min || 1
  const pts = values.map((v, i) => {
    const x = (i / (values.length - 1)) * w
    const y = h - 3 - ((v - min) / rng) * (h - 6)
    return [x, y] as const
  })
  const d = pts.map((p, i) => (i ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1)).join(' ')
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
      <path d={d} fill="none" stroke={color} strokeWidth={strokeW} strokeLinecap="round" strokeLinejoin="round"
        vectorEffect={fluid ? 'non-scaling-stroke' : undefined} />
      <circle cx={pts[pts.length - 1][0]} cy={pts[pts.length - 1][1]} r="2.4" fill={color} />
    </svg>
  )
}
