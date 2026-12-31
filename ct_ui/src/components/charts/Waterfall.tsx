import { useEffect, useRef, useState } from 'react'
import { axisWidth, niceMax, waterfallBars } from '../../lib/chartMath'
import type { WaterfallData } from '../../types/card'

const FILL = {
  up: 'color-mix(in srgb, var(--accent) 48%, #fff)', down: 'color-mix(in srgb, var(--accent) 20%, #fff)', total: 'var(--data-strong)',
}

/** Steps that add up: each delta floats from the running total, a total stands on zero,
 *  and a thin connector carries the level from one bar to the next. */
export function Waterfall({ data, yfmt = (v) => String(v), height = 200 }: {
  data: WaterfallData; yfmt?: (v: number) => string; height?: number
}) {
  const wrap = useRef<HTMLDivElement>(null)
  const [w, setW] = useState(520)
  useEffect(() => {
    if (!wrap.current) return
    const ro = new ResizeObserver((es) => setW(es[0].contentRect.width))
    ro.observe(wrap.current)
    return () => ro.disconnect()
  }, [])
  const [hover, setHover] = useState<number | null>(null)
  const bars = waterfallBars(data.steps)
  const padR = 8, padT = 14, padB = 34
  const max = niceMax(Math.max(0, ...bars.map((b) => Math.max(b.from, b.to))) * 1.05)
  const padL = axisWidth([0, 0.5, 1].map((t) => yfmt(Math.round(t * max * 10) / 10)))
  const n = Math.max(1, bars.length)
  const band = (w - padL - padR) / n
  const barW = Math.min(band * 0.6, 56)
  const y = (v: number) => padT + (1 - Math.max(0, v) / max) * (height - padT - padB)

  if (!bars.length) return <div style={{ color: 'var(--text-faint)', fontSize: 13, textAlign: 'center', padding: 16 }}>No steps</div>
  return (
    <div ref={wrap} style={{ width: '100%', position: 'relative' }}>
      <svg width={w} height={height} viewBox={`0 0 ${w} ${height}`} style={{ display: 'block' }} data-testid="waterfall"
        onMouseLeave={() => setHover(null)}>
        {[0, 0.5, 1].map((t) => (
          <g key={t}>
            <line x1={padL} x2={w - padR} y1={y(t * max)} y2={y(t * max)} stroke="var(--border-soft)" strokeWidth="1" />
            <text x={padL - 8} y={y(t * max) + 3} textAnchor="end" fontSize="12" fill="var(--text-faint)">{yfmt(Math.round(t * max * 10) / 10)}</text>
          </g>
        ))}
        {bars.map((b, i) => {
          const cx = padL + band * i + band / 2
          const top = y(Math.max(b.from, b.to)), bottom = y(Math.min(b.from, b.to))
          const next = bars[i + 1]
          return (
            <g key={b.name + i} data-step={b.name} data-kind={b.kind} onMouseEnter={() => setHover(i)}>
              <rect x={cx - band / 2} y={0} width={band} height={height} fill="transparent" />
              <rect data-testid="waterfall-bar" x={cx - barW / 2} y={top} width={barW} height={Math.max(1, bottom - top)} rx={Math.min(8, (bottom - top) / 2)}
                fill={b.kind === 'total' ? FILL.total : b.to >= b.from ? FILL.up : FILL.down} opacity={hover === i ? 1 : 0.92} />
              {next && (
                <line data-testid="waterfall-connector" x1={cx + barW / 2} x2={cx + band - barW / 2} y1={y(b.to)} y2={y(b.to)}
                  stroke="var(--border-strong)" strokeWidth="1" strokeDasharray="2 2" />
              )}
              <text x={cx} y={top - 4} textAnchor="middle" fontSize="12" fontWeight="800" fill="var(--text)">{yfmt(b.value)}</text>
              <text x={cx} y={height - 20} textAnchor="middle" fontSize="12" fill="var(--text-soft)">
                {b.name.length > 14 ? `${b.name.slice(0, 13)}…` : b.name}
                <title>{b.name}</title>
              </text>
            </g>
          )
        })}
      </svg>
      {hover != null && (
        <div role="tooltip" style={{ position: 'absolute', top: 4, zIndex: 2, pointerEvents: 'none',
          left: Math.min(Math.max(4, padL + band * hover - 20), w - 150),
          background: 'var(--gray-900)', color: '#fff', padding: '6px 9px', borderRadius: 8, fontSize: 12,
          boxShadow: 'var(--shadow-pop)' }}>
          <div style={{ opacity: 0.7 }}>{bars[hover].name}</div>
          <div className="tnum">
            {bars[hover].kind === 'total' ? '' : bars[hover].value >= 0 ? '+' : '−'}{yfmt(Math.abs(bars[hover].value))} {data.unit}
            {bars[hover].kind === 'delta' && <span style={{ opacity: 0.7 }}> · running {yfmt(bars[hover].to)}</span>}
          </div>
        </div>
      )}
    </div>
  )
}
