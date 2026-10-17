import { useEffect, useId, useRef, useState } from 'react'
import type { SeriesItem } from '../../types/card'
import { gappedPath } from '../../lib/chartMath'

const ACCENT = 'var(--accent)'

/** A series' stroke: a target dashed mid-grey, last year light grey, otherwise as set. */
function look(s: SeriesItem) {
  if (s.role === 'target') return { col: 'var(--gray-400)', width: 1.6, dashed: true, fill: false }
  if (s.role === 'previous') return { col: 'var(--gray-300)', width: 1.6, dashed: false, fill: false }
  return { col: s.color ?? (s.accent ? ACCENT : 'var(--gray-300)'), width: s.accent ? 2.4 : s.color ? 2 : 1.6,
    dashed: !!s.dashed, fill: !!s.accent }
}

function niceMax(v: number): number {
  const pow = Math.pow(10, Math.floor(Math.log10(v)))
  const n = v / pow
  const step = n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10
  return step * pow
}

export function LineChart({
  labels, series, yfmt = (v) => String(v), sparse = false, height = 190, tipLabels,
}: {
  labels: (string | number)[]
  /** Fuller labels for the tooltip; the axis labels otherwise. */
  tipLabels?: string[]
  series: SeriesItem[]
  yfmt?: (v: number) => string
  sparse?: boolean
  height?: number
}) {
  const wrap = useRef<HTMLDivElement>(null)
  const [w, setW] = useState(520)
  useEffect(() => {
    if (!wrap.current) return
    const ro = new ResizeObserver((es) => setW(es[0].contentRect.width))
    ro.observe(wrap.current)
    return () => ro.disconnect()
  }, [])
  const fillId = 'lc' + useId().replace(/:/g, '')
  const padL = 40, padR = 12, padT = 12, padB = 24
  const h = height
  const allVals = series.flatMap((s) => s.values).filter((v): v is number => v != null)
  const max = niceMax(Math.max(...allVals) * 1.08)
  const min = 0
  const n = labels.length
  const x = (i: number) => padL + (i / (n - 1)) * (w - padL - padR)
  const y = (v: number) => padT + (1 - (v - min) / (max - min)) * (h - padT - padB)
  const gridY = [0, 0.25, 0.5, 0.75, 1].map((t) => min + t * (max - min))
  const [hover, setHover] = useState<number | null>(null)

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
        <defs>
          <linearGradient id={fillId} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor={ACCENT} stopOpacity="0.16" />
            <stop offset="1" stopColor={ACCENT} stopOpacity="0" />
          </linearGradient>
        </defs>
        {gridY.map((gv, i) => (
          <g key={i}>
            <line x1={padL} x2={w - padR} y1={y(gv)} y2={y(gv)} stroke="var(--border)" strokeWidth="1" />
            <text x={padL - 8} y={y(gv) + 3} textAnchor="end" fontSize="10" fill="var(--text-faint)" fontFamily="var(--font-mono)">{yfmt(Math.round(gv))}</text>
          </g>
        ))}
        {labels.map((l, i) => (!sparse || i % Math.ceil(n / 8) === 0 || i === n - 1) && (
          <text key={i} x={x(i)} y={h - 7} textAnchor="middle" fontSize="10" fill="var(--text-faint)" fontFamily="var(--font-mono)">{l}</text>
        ))}
        {series.map((s, si) => {
          const d = gappedPath(s.values, x, y)
          const lk = look(s)
          return (
            <g key={si} data-role={s.role}>
              {lk.fill && <path d={d + ` L ${x(n - 1)} ${y(0)} L ${x(0)} ${y(0)} Z`} fill={`url(#${fillId})`} />}
              <path d={d} fill="none" stroke={lk.col} strokeWidth={lk.width}
                strokeDasharray={lk.dashed ? '4 4' : 'none'} strokeLinecap="round" strokeLinejoin="round" />
            </g>
          )
        })}
        {hover != null && (
          <g>
            <line x1={x(hover)} x2={x(hover)} y1={padT} y2={h - padB} stroke="var(--accent)" strokeWidth="1" strokeOpacity="0.35" />
            {series.map((s, si) => s.values[hover] == null ? null : <circle key={si} cx={x(hover)} cy={y(s.values[hover]!)} r="3.5" fill="var(--surface)" stroke={s.role ? look(s).col : s.color ?? (s.accent ? ACCENT : 'var(--gray-400)')} strokeWidth="2" />)}
          </g>
        )}
      </svg>
      {hover != null && (
        <div style={{ position: 'absolute', left: Math.min(Math.max(x(hover) - 60, 4), w - 124), top: 4,
          background: 'var(--gray-900)', color: '#fff', padding: '7px 10px', borderRadius: 8,
          fontSize: 11, pointerEvents: 'none', boxShadow: 'var(--shadow-pop)', minWidth: 96 }}>
          <div style={{ opacity: 0.6, marginBottom: 3, fontFamily: 'var(--font-mono)' }}>{tipLabels?.[hover] ?? labels[hover]}</div>
          {series.map((s, si) => (
            <div key={si} style={{ display: 'flex', justifyContent: 'space-between', gap: 12 }}>
              <span style={{ opacity: 0.8 }}>{s.name}</span>
              <span className="mono" style={{ fontWeight: 600 }}>{s.values[hover] == null ? '–' : yfmt(s.values[hover]!)}</span>
            </div>
          ))}
        </div>
      )}
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '4px 14px', marginTop: 6, paddingLeft: 40 }}>
        {series.map((s, si) => (
          <div key={si} style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 11, color: 'var(--text-soft)' }}>
            <span style={{ width: 14, height: 0, borderTop: `2px ${look(s).dashed ? 'dashed' : 'solid'} ${look(s).col}` }} />
            {s.name}
          </div>
        ))}
      </div>
    </div>
  )
}
