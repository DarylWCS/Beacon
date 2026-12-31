import { useEffect, useRef, useState } from 'react'
import type { SeriesItem } from '../../types/card'
import { axisWidth, gappedPath } from '../../lib/chartMath'

const INK = 'var(--data-strong)'

/** A series' stroke: the actual thick and near-black, a target dashed mid-grey, last year
 *  light grey, otherwise as set. */
function look(s: SeriesItem) {
  if (s.role === 'target') return { col: 'var(--plan)', width: 2, dashed: true }
  if (s.role === 'previous') return { col: 'var(--gray-300)', width: 2, dashed: false }
  return { col: s.color ?? (s.accent ? INK : 'var(--gray-300)'), width: s.accent ? 3.5 : s.color ? 2.5 : 2,
    dashed: !!s.dashed }
}

function niceMax(v: number): number {
  const pow = Math.pow(10, Math.floor(Math.log10(v)))
  const n = v / pow
  const step = n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10
  return step * pow
}

export function LineChart({
  labels, series, yfmt = (v) => String(v), sparse = false, height = 190, tipLabels, partialLast = false,
}: {
  labels: (string | number)[]
  /** Fuller labels for the tooltip; the axis labels otherwise. */
  tipLabels?: string[]
  series: SeriesItem[]
  yfmt?: (v: number) => string
  sparse?: boolean
  height?: number
  /** The last point is the period in progress: drawn as a hollow circle. */
  partialLast?: boolean
}) {
  const wrap = useRef<HTMLDivElement>(null)
  const [w, setW] = useState(520)
  useEffect(() => {
    if (!wrap.current) return
    const ro = new ResizeObserver((es) => setW(es[0].contentRect.width))
    ro.observe(wrap.current)
    return () => ro.disconnect()
  }, [])
  const padR = 12, padT = 12, padB = 24
  const h = height
  const allVals = series.flatMap((s) => s.values).filter((v): v is number => v != null)
  const max = niceMax(Math.max(...allVals) * 1.08)
  const padL = axisWidth([0.25, 0.5, 0.75, 1].map((t) => yfmt(Math.round(t * max))))
  const min = 0
  const n = labels.length
  const x = (i: number) => padL + (i / Math.max(1, n - 1)) * (w - padL - padR)
  const y = (v: number) => padT + (1 - (v - min) / (max - min)) * (h - padT - padB)
  const gridY = [0, 0.25, 0.5, 0.75, 1].map((t) => min + t * (max - min))
  const [hover, setHover] = useState<number | null>(null)
  // Label every bucket while they fit, else every few. The last one always shows, ending at
  // the edge when it is long ("14 (so far)"), and the ones it would run into give way.
  const labelW = (i: number) => String(labels[i]).length * 7 + 10
  const step = (w - padL - padR) / Math.max(1, n - 1)
  const widest = Math.max(0, ...labels.slice(0, partialLast ? -1 : undefined).map((_, i) => labelW(i)))
  const every = Math.max(1, Math.ceil(widest / step), sparse ? Math.ceil(n / 8) : 1)
  const lastAtEdge = labelW(n - 1) / 2 > padR + 10
  const lastFrom = lastAtEdge ? w - labelW(n - 1) : x(n - 1) - labelW(n - 1) / 2
  const labelled = (i: number) => i === n - 1 || (i % every === 0 && x(i) + labelW(i) / 2 <= lastFrom)

  return (
    <div ref={wrap} style={{ width: '100%', position: 'relative' }}>
      <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} style={{ display: 'block' }}
        onMouseLeave={() => setHover(null)}
        onMouseMove={(e) => {
          const r = e.currentTarget.getBoundingClientRect()
          const mx = e.clientX - r.left
          const i = Math.round(((mx - padL) / (w - padL - padR)) * (n - 1))
          setHover(Math.max(0, Math.min(n - 1, i)))
        }}>
        {gridY.map((gv, i) => (
          <g key={i}>
            <line x1={padL} x2={w - padR} y1={y(gv)} y2={y(gv)} stroke="var(--border-soft)" strokeWidth="1" />
            <text x={padL - 8} y={y(gv) + 3} textAnchor="end" fontSize="12" fill="var(--text-faint)">{yfmt(Math.round(gv))}</text>
          </g>
        ))}
        {labels.map((l, i) => labelled(i) && (
          <text key={i} x={i === n - 1 && lastAtEdge ? w : x(i)} y={h - 7} textAnchor={i === n - 1 && lastAtEdge ? 'end' : 'middle'} fontSize="12" fill="var(--text-faint)">{l}</text>
        ))}
        {/* the actual last, so it is on top of the plan and last year */}
        {[...series].sort((a, b) => Number(!a.role) - Number(!b.role)).map((s, si) => {
          const d = gappedPath(s.values, x, y)
          const lk = look(s)
          return (
            <g key={si} data-role={s.role}>
              <path d={d} fill="none" stroke={lk.col} strokeWidth={lk.width}
                strokeDasharray={lk.dashed ? '6 6' : 'none'} strokeLinecap={lk.dashed ? 'butt' : 'round'} strokeLinejoin="round" />
              {partialLast && !s.role && s.values[n - 1] != null && (
                <circle data-testid="line-partial" cx={x(n - 1)} cy={y(s.values[n - 1]!)} r="5.5" fill="var(--surface)" stroke={lk.col} strokeWidth="3" />
              )}
            </g>
          )
        })}
        {hover != null && (
          <g>
            <line x1={x(hover)} x2={x(hover)} y1={padT} y2={h - padB} stroke="var(--gray-400)" strokeWidth="1" strokeOpacity="0.6" />
            {series.map((s, si) => s.values[hover] == null ? null : <circle key={si} cx={x(hover)} cy={y(s.values[hover]!)} r="3.5" fill="var(--surface)" stroke={s.role ? look(s).col : s.color ?? (s.accent ? INK : 'var(--gray-400)')} strokeWidth="2" />)}
          </g>
        )}
      </svg>
      {hover != null && (
        <div style={{ position: 'absolute', left: Math.min(Math.max(x(hover) - 60, 4), w - 124), top: 4,
          background: 'var(--gray-900)', color: '#fff', padding: '7px 10px', borderRadius: 8,
          fontSize: 12, pointerEvents: 'none', boxShadow: 'var(--shadow-pop)', minWidth: 96 }}>
          <div style={{ opacity: 0.6, marginBottom: 3 }}>{tipLabels?.[hover] ?? labels[hover]}</div>
          {series.map((s, si) => (
            <div key={si} style={{ display: 'flex', justifyContent: 'space-between', gap: 12 }}>
              <span style={{ opacity: 0.8 }}>{s.name}</span>
              <span className="tnum" style={{ fontWeight: 600 }}>{s.values[hover] == null ? '–' : yfmt(s.values[hover]!)}</span>
            </div>
          ))}
        </div>
      )}
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '4px 14px', marginTop: 6, paddingLeft: 40 }}>
        {series.map((s, si) => (
          <div key={si} style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, color: 'var(--text-soft)' }}>
            <span style={{ width: 14, height: 0, borderTop: `2px ${look(s).dashed ? 'dashed' : 'solid'} ${look(s).col}` }} />
            {s.name}
          </div>
        ))}
      </div>
    </div>
  )
}
