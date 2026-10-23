import { useEffect, useRef, useState } from 'react'
import { niceMax, segmentColor } from '../../lib/chartMath'
import type { StackedBarData } from '../../types/card'

/** Composition: each bar is a stack of segments, bottom to top in the order given, with
 *  "Other" in grey. The tooltip lists every segment and the total. */
export function StackedBar({ data, yfmt = (v) => String(v), height = 190 }: {
  data: StackedBarData; yfmt?: (v: number) => string; height?: number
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
  const n = data.labels.length
  const totals = data.labels.map((_, i) => data.series.reduce((t, s) => t + (s.values[i] ?? 0), 0))
  const max = niceMax(Math.max(0, ...totals) * 1.05)
  const across = !!data.horizontal
  const padL = across ? Math.min(Math.max(4, ...data.labels.map((l) => l.length)) * 6.2 + 8, w * 0.3) : 40
  const padR = 8, padT = 10, padB = across ? 4 : 24
  const rowH = 24
  const h = across ? padT + n * rowH + padB : height
  const band = across ? rowH : (w - padL - padR) / Math.max(1, n)
  const thick = Math.min(band * 0.62, across ? 16 : 48)
  const scale = (v: number) => (v / max) * (across ? w - padL - padR : h - padT - padB)

  if (!n) return <div style={{ color: 'var(--text-faint)', fontSize: 12.5, textAlign: 'center', padding: 16 }}>No data</div>
  return (
    <div ref={wrap} style={{ width: '100%', position: 'relative' }}>
      <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} style={{ display: 'block' }} data-testid="stacked"
        onMouseLeave={() => setHover(null)}>
        {!across && [0, 0.5, 1].map((t) => (
          <g key={t}>
            <line x1={padL} x2={w - padR} y1={h - padB - scale(t * max)} y2={h - padB - scale(t * max)}
              stroke="var(--border)" strokeWidth="1" />
            <text x={padL - 8} y={h - padB - scale(t * max) + 3} textAnchor="end" fontSize="11"
              fill="var(--text-faint)" fontFamily="var(--font-mono)">{yfmt(Math.round(t * max))}</text>
          </g>
        ))}
        {data.labels.map((label, i) => {
          let acc = 0
          const mid = (across ? padT : padL) + band * i + band / 2
          return (
            <g key={label + i} data-stack={label} onMouseEnter={() => setHover(i)}>
              <rect x={across ? 0 : mid - band / 2} y={across ? mid - band / 2 : 0} width={across ? w : band}
                height={across ? band : h} fill="transparent" />
              {data.series.map((s, si) => {
                const v = Math.max(0, s.values[i] ?? 0)
                const from = acc
                acc += v
                const len = scale(v)
                return across
                  ? <rect key={si} data-seg={s.name} x={padL + scale(from)} y={mid - thick / 2} width={len} height={thick}
                      fill={segmentColor(s, si)} />
                  : <rect key={si} data-seg={s.name} x={mid - thick / 2} y={h - padB - scale(from) - len} width={thick}
                      height={len} fill={segmentColor(s, si)} />
              })}
              <text x={across ? padL - 8 : mid} y={across ? mid + 4 : h - 7} textAnchor={across ? 'end' : 'middle'}
                fontSize="11" fill="var(--text-soft)">{label}</text>
            </g>
          )
        })}
      </svg>
      {hover != null && (
        <div role="tooltip" style={{ position: 'absolute', top: 4, zIndex: 2, pointerEvents: 'none',
          left: Math.min(Math.max(4, (across ? padL : padL + band * hover) - 20), w - 160),
          background: 'var(--gray-900)', color: '#fff', padding: '7px 10px', borderRadius: 8, fontSize: 11,
          boxShadow: 'var(--shadow-pop)', minWidth: 120 }}>
          <div style={{ opacity: 0.6, marginBottom: 3 }}>{data.labels[hover]}</div>
          {[...data.series].reverse().map((s) => (
            <div key={s.name} style={{ display: 'flex', justifyContent: 'space-between', gap: 12 }}>
              <span style={{ opacity: 0.8 }}>{s.name}</span>
              <span className="mono">{yfmt(s.values[hover] ?? 0)}</span>
            </div>
          ))}
          <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, borderTop: '1px solid rgba(255,255,255,.2)',
            marginTop: 3, paddingTop: 3, fontWeight: 600 }}>
            <span>Total</span><span className="mono">{yfmt(totals[hover])} {data.unit}</span>
          </div>
        </div>
      )}
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '4px 14px', marginTop: 6, paddingLeft: across ? 0 : 40 }}>
        {data.series.map((s, si) => (
          <div key={s.name} style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 11, color: 'var(--text-soft)' }}>
            <span style={{ width: 10, height: 10, borderRadius: 2, background: segmentColor(s, si) }} />{s.name}
          </div>
        ))}
      </div>
    </div>
  )
}
