import { useEffect, useRef, useState } from 'react'
import type { Rag } from '../../types/card'

const RAG_COLOR: Record<Rag, string> = { red: 'var(--neg)', amber: 'var(--warn)', green: 'var(--pos)' }

function niceMax(v: number): number {
  const pow = Math.pow(10, Math.floor(Math.log10(v)))
  const n = v / pow
  const step = n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10
  return step * pow
}

export function BarChart({
  labels, values, yfmt = (v) => String(v), height = 190, target, rag,
}: {
  labels: string[]
  values: number[]
  yfmt?: (v: number) => string
  height?: number
  /** One dashed line across every bar, as on the horizontal bar. */
  target?: number | null
  /** Per-bar threshold colour, when the metric has thresholds. */
  rag?: (Rag | null)[]
}) {
  const wrap = useRef<HTMLDivElement>(null)
  const [w, setW] = useState(520)
  useEffect(() => {
    if (!wrap.current) return
    const ro = new ResizeObserver((es) => setW(es[0].contentRect.width))
    ro.observe(wrap.current)
    return () => ro.disconnect()
  }, [])
  const padL = 40, padR = 8, padT = 12, padB = 24, h = height
  const max = niceMax(Math.max(...values, target ?? 0) * 1.1)
  const n = values.length
  const bw = (w - padL - padR) / n
  const barW = Math.min(bw * 0.56, 54)
  const y = (v: number) => padT + (1 - v / max) * (h - padT - padB)
  const gridY = [0, 0.5, 1].map((t) => t * max)
  const [hover, setHover] = useState<number | null>(null)
  return (
    <div ref={wrap} style={{ width: '100%' }}>
      <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} style={{ display: 'block' }}>
        {gridY.map((gv, i) => (
          <g key={i}>
            <line x1={padL} x2={w - padR} y1={y(gv)} y2={y(gv)} stroke="var(--border)" strokeWidth="1" />
            <text x={padL - 8} y={y(gv) + 3} textAnchor="end" fontSize="10" fill="var(--text-faint)" fontFamily="var(--font-mono)">{yfmt(Math.round(gv))}</text>
          </g>
        ))}
        {values.map((v, i) => {
          const cx = padL + bw * i + bw / 2
          const top = y(v)
          const on = hover === i
          return (
            <g key={i} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)} style={{ cursor: 'default' }}>
              <rect x={cx - barW / 2} y={padT} width={barW} height={h - padT - padB} fill="transparent" />
              <rect x={cx - barW / 2} y={top} width={barW} height={Math.max(0, h - padB - top)} rx="3"
                fill={rag?.[i] ? RAG_COLOR[rag[i]!] : on ? 'var(--accent-strong)' : 'var(--accent)'}
                opacity={on ? 1 : 0.9} style={{ transition: 'fill .12s' }} />
              {on && <text x={cx} y={top - 6} textAnchor="middle" fontSize="11" fontWeight="600" fill="var(--text)" fontFamily="var(--font-mono)">{yfmt(v)}</text>}
              <text x={cx} y={h - 7} textAnchor="middle" fontSize="10" fill="var(--text-soft)">{labels[i]}</text>
            </g>
          )
        })}
        {target != null && (
          <g data-testid="bar-target">
            <line x1={padL} x2={w - padR} y1={y(target)} y2={y(target)} stroke="var(--gray-900)"
              strokeWidth="1.5" strokeDasharray="4 3" />
            <text x={w - padR} y={y(target) - 4} textAnchor="end" fontSize="10" fill="var(--text-soft)"
              fontFamily="var(--font-mono)">{yfmt(target)}</text>
          </g>
        )}
      </svg>
    </div>
  )
}
