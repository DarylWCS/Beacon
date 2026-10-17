import { useEffect, useId, useRef, useState } from 'react'
import { heatLevel } from '../../lib/chartMath'
import type { HeatmapData } from '../../types/card'

const CELL_H = 22
const LEGEND_STEPS = 5

/** Hour of day x day (or any two axes): one cell per pair in a single-hue ramp from faint to
 *  full accent, a hatched cell where there is no data, and a 5-step legend underneath. */
export function Heatmap({ data, yfmt = (v) => String(v) }: { data: HeatmapData; yfmt?: (v: number) => string }) {
  const wrap = useRef<HTMLDivElement>(null)
  const [w, setW] = useState(520)
  useEffect(() => {
    if (!wrap.current) return
    const ro = new ResizeObserver((es) => setW(es[0].contentRect.width))
    ro.observe(wrap.current)
    return () => ro.disconnect()
  }, [])
  const hatch = 'hm' + useId().replace(/:/g, '')
  const [hover, setHover] = useState<{ r: number; c: number } | null>(null)

  const nums = data.values.flat().filter((v): v is number => v != null)
  const lo = nums.length ? Math.min(...nums) : 0
  const hi = nums.length ? Math.max(...nums) : 0
  const padL = Math.min(Math.max(4, ...data.rows.map((r) => r.length)) * 6.2 + 8, w * 0.25)
  const padT = 16
  const cw = data.cols.length ? (w - padL) / data.cols.length : 0
  // Past 14 columns, label every few so they do not overlap.
  const every = data.cols.length > 14 ? Math.ceil(data.cols.length / 8) : 1
  const h = padT + data.rows.length * CELL_H

  if (!data.rows.length || !data.cols.length) {
    return <div style={{ color: 'var(--text-faint)', fontSize: 12.5, textAlign: 'center', padding: 16 }}>No data</div>
  }
  const hv = hover ? data.values[hover.r]?.[hover.c] : undefined
  return (
    <div ref={wrap} style={{ width: '100%', position: 'relative' }}>
      <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} style={{ display: 'block' }} data-testid="heatmap"
        onMouseLeave={() => setHover(null)}>
        <defs>
          <pattern id={hatch} width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <rect width="5" height="5" fill="var(--gray-100)" />
            <line x1="0" y1="0" x2="0" y2="5" stroke="var(--gray-200)" strokeWidth="1.5" />
          </pattern>
        </defs>
        {data.cols.map((c, ci) => (ci % every === 0 || ci === data.cols.length - 1) && (
          <text key={c + ci} x={padL + ci * cw + cw / 2} y={11} textAnchor="middle" fontSize="10"
            fill="var(--text-faint)" fontFamily="var(--font-mono)">{c}</text>
        ))}
        {data.rows.map((r, ri) => (
          <g key={r + ri}>
            <text x={padL - 6} y={padT + ri * CELL_H + CELL_H / 2 + 3} textAnchor="end" fontSize="10"
              fill="var(--text-soft)" fontFamily="var(--font-mono)">{r}</text>
            {data.cols.map((c, ci) => {
              const v = data.values[ri]?.[ci] ?? null
              const atTarget = v != null && data.target != null &&
                (data.lowerIsBetter ? v <= data.target : v >= data.target)
              return (
                <rect key={c + ci} data-cell={`${ri}:${ci}`} data-null={v == null ? 'true' : undefined}
                  x={padL + ci * cw + 1} y={padT + ri * CELL_H + 1} width={Math.max(0, cw - 2)} height={CELL_H - 2} rx="2"
                  fill={v == null ? `url(#${hatch})` : 'var(--accent)'}
                  fillOpacity={v == null ? 1 : heatLevel(v, lo, hi, data.lowerIsBetter)}
                  stroke={atTarget ? 'var(--gray-900)' : 'none'} strokeWidth={atTarget ? 1 : 0}
                  onMouseEnter={() => setHover({ r: ri, c: ci })} />
              )
            })}
          </g>
        ))}
      </svg>
      {hover && (
        <div role="tooltip" style={{ position: 'absolute', zIndex: 2, pointerEvents: 'none',
          left: Math.min(padL + hover.c * cw, w - 130), top: padT + (hover.r + 1) * CELL_H + 2,
          background: 'var(--gray-900)', color: '#fff', padding: '6px 9px', borderRadius: 8, fontSize: 11,
          boxShadow: 'var(--shadow-pop)' }}>
          <div style={{ opacity: 0.7 }}>{data.cols[hover.c]} · {data.rows[hover.r]}</div>
          <div className="mono">{hv == null ? 'no data' : `${yfmt(hv)} ${data.unit}`}</div>
        </div>
      )}
      <div data-testid="heatmap-legend" style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 8,
        paddingLeft: padL, fontSize: 10.5, color: 'var(--text-faint)', fontFamily: 'var(--font-mono)' }}>
        <span>{yfmt(data.lowerIsBetter ? hi : lo)}</span>
        {Array.from({ length: LEGEND_STEPS }, (_, i) => (
          <span key={i} style={{ width: 16, height: 10, borderRadius: 2, background: 'var(--accent)',
            opacity: 0.08 + (0.92 * i) / (LEGEND_STEPS - 1) }} />
        ))}
        <span>{yfmt(data.lowerIsBetter ? lo : hi)}</span>
        {data.unit && <span>{data.unit}</span>}
      </div>
    </div>
  )
}
