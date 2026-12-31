import { useEffect, useRef, useState } from 'react'
import { barPath, BREACH_BAR, BREACH_TEXT, niceMax, sortBars } from '../../lib/chartMath'
import type { Rag } from '../../types/card'

const ROW_H = 34
const BAR_H = 22
/** Rows shown before the chart scrolls inside the card. */
const MAX_ROWS_SHOWN = 10

/** A bar chart drawn across: full labels on the left, one 22px bar per row, an optional
 *  dashed target line over every bar, and a breached bar in red or amber. */
export function HBarChart({
  labels, values, yfmt = (v) => String(v), sort = 'none', target, rag, accent,
}: {
  labels: string[]
  values: number[]
  yfmt?: (v: number) => string
  sort?: 'desc' | 'asc' | 'none'
  target?: number | null
  rag?: (Rag | null)[]
  accent?: number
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
  const rows = sortBars(labels, values, rag, sort)
  const accentLabel = accent != null ? labels[accent] : undefined
  const labelW = Math.min(Math.max(...rows.map((r) => r.label.length), 4) * 7.8 + 10, w * 0.38)
  // wide enough for the longest value at 12px bold (about 7.6px a character)
  const valueW = Math.min(Math.max(...rows.map((r) => yfmt(r.value).length), 4) * 7.6 + 10, w * 0.3)
  const padT = target != null ? 16 : 4
  const plotL = labelW, plotR = w - valueW
  const max = niceMax(Math.max(...rows.map((r) => r.value), target ?? 0) * 1.05)
  const x = (v: number) => plotL + (Math.max(0, v) / max) * (plotR - plotL)
  const h = padT + rows.length * ROW_H + 4

  return (
    <div ref={wrap} className="scroll" style={{ width: '100%', maxHeight: padT + MAX_ROWS_SHOWN * ROW_H + 8, overflowY: 'auto' }}>
      <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} style={{ display: 'block' }} data-testid="hbar">
        {rows.map((r, i) => {
          const top = padT + i * ROW_H
          const on = hover === i
          const fill = r.rag ? BREACH_BAR[r.rag] : on || r.label === accentLabel ? 'var(--data-strong)' : 'var(--data)'
          return (
            <g key={r.label + i} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)} data-bar={r.label}>
              <rect x={0} y={top} width={w} height={ROW_H} fill="transparent" />
              <text x={plotL - 8} y={top + ROW_H / 2 + 4} textAnchor="end" fontSize="12" fontWeight="600" fill="var(--text)">
                {r.label}
                <title>{r.label}</title>
              </text>
              <path data-testid="bar-fill" fill={fill} opacity={on ? 1 : 0.92}
                d={barPath(plotL, top + (ROW_H - BAR_H) / 2, x(r.value) - plotL, BAR_H, BAR_H / 2, 'right')} />
              <text x={plotR + 6} y={top + ROW_H / 2 + 4} fontSize="12" fontWeight="800" className="tnum"
                fill={r.rag ? BREACH_TEXT[r.rag] : 'var(--text)'}>{yfmt(r.value)}</text>
            </g>
          )
        })}
        {target != null && (
          <g data-testid="bar-target">
            <line x1={x(target)} x2={x(target)} y1={padT - 4} y2={h - 2} stroke="var(--plan)"
              strokeWidth="2" strokeDasharray="5 4" />
            <text x={x(target)} y={11} textAnchor="middle" fontSize="12" fill="var(--text-soft)">{yfmt(target)}</text>
          </g>
        )}
      </svg>
    </div>
  )
}
