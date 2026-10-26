import { useEffect, useRef, useState } from 'react'
import { niceMax, sortBars } from '../../lib/chartMath'
import type { Rag } from '../../types/card'

const RAG_COLOR: Record<Rag, string> = { red: 'var(--neg)', amber: 'var(--warn)', green: 'var(--pos)' }
const ROW_H = 24
/** Rows shown before the chart scrolls inside the card. */
const MAX_ROWS_SHOWN = 12

/** A bar chart drawn across: full labels on the left, one 24px row per bar, an optional
 *  dashed target line over every bar, and per-bar RAG colour when the metric has one. */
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
  const labelW = Math.min(Math.max(...rows.map((r) => r.label.length), 4) * 6.4 + 8, w * 0.38)
  // wide enough for the longest value at 11px mono (about 6.7px a character)
  const valueW = Math.min(Math.max(...rows.map((r) => yfmt(r.value).length), 4) * 6.7 + 10, w * 0.3)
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
          const fill = r.rag ? RAG_COLOR[r.rag] : on || r.label === accentLabel ? 'var(--data-strong)' : 'var(--data)'
          return (
            <g key={r.label + i} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)} data-bar={r.label}>
              <rect x={0} y={top} width={w} height={ROW_H} fill="transparent" />
              <text x={plotL - 8} y={top + ROW_H / 2 + 4} textAnchor="end" fontSize="11" fill="var(--text-soft)">
                {r.label}
                <title>{r.label}</title>
              </text>
              <rect x={plotL} y={top + 5} width={Math.max(0, x(r.value) - plotL)} height={ROW_H - 10} rx="3"
                fill={fill} opacity={on ? 1 : 0.9} />
              <text x={plotR + 6} y={top + ROW_H / 2 + 4} fontSize="11" fontWeight={on ? 600 : 400}
                fill="var(--text)" fontFamily="var(--font-mono)">{yfmt(r.value)}</text>
            </g>
          )
        })}
        {target != null && (
          <g data-testid="bar-target">
            <line x1={x(target)} x2={x(target)} y1={padT - 4} y2={h - 2} stroke="var(--gray-900)"
              strokeWidth="1.5" strokeDasharray="4 3" />
            <text x={x(target)} y={10} textAnchor="middle" fontSize="11" fill="var(--text-soft)"
              fontFamily="var(--font-mono)">{yfmt(target)}</text>
          </g>
        )}
      </svg>
    </div>
  )
}
