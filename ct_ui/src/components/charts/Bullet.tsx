import { useEffect, useRef, useState } from 'react'
import { bandSegments, bulletMax } from '../../lib/chartMath'
import type { BulletData, BulletRow, Rag } from '../../types/card'

const RAG_COLOR: Record<Rag, string> = { red: 'var(--neg)', amber: 'var(--warn)', green: 'var(--pos)' }
const ROW_H = 28

function Row({ row, max, w, labelW, valueW, lowerIsBetter, yfmt, unit, onHover, on }: {
  row: BulletRow; max: number; w: number; labelW: number; valueW: number; lowerIsBetter: boolean
  yfmt: (v: number) => string; unit: string; onHover: (on: boolean) => void; on: boolean
}) {
  const plotL = labelW, plotR = w - valueW
  const x = (v: number) => plotL + (Math.min(Math.max(v, 0), max) / max) * (plotR - plotL)
  const clipped = row.value > max
  const bar = row.rag ? RAG_COLOR[row.rag] : 'var(--data)'
  return (
    <g onMouseEnter={() => onHover(true)} onMouseLeave={() => onHover(false)} data-row={row.label}>
      <rect x={0} y={0} width={w} height={ROW_H} fill="transparent" />
      <text x={plotL - 8} y={ROW_H / 2 + 4} textAnchor="end" fontSize="11" fill="var(--text-soft)">{row.label}</text>
      <rect x={plotL} y={4} width={plotR - plotL} height={ROW_H - 8} fill="var(--band-track)" rx="2" />
      {bandSegments(row.bands, max, lowerIsBetter).map((s, i) => (
        <rect key={i} data-band={i} x={x(s.from)} y={4} width={x(s.to) - x(s.from)} height={ROW_H - 8} fill={s.fill} />
      ))}
      <rect data-testid="bullet-value" x={plotL} y={ROW_H / 2 - 5} width={Math.max(0, x(row.value) - plotL)} height={10}
        fill={bar} opacity={on ? 1 : 0.92} />
      {row.target != null && (
        <line data-testid="bullet-target" x1={x(row.target)} x2={x(row.target)} y1={ROW_H / 2 - 9} y2={ROW_H / 2 + 9}
          stroke="var(--gray-900)" strokeWidth="2" />
      )}
      <text x={plotR + 6} y={ROW_H / 2 + 4} fontSize="11" fill="var(--text)" className="tnum" fontFamily="var(--font-mono)">
        {yfmt(row.value)}{unit && <tspan fill="var(--text-faint)"> {unit}</tspan>}{clipped ? ' ▸' : ''}
      </text>
    </g>
  )
}

/** Actual against target, one row per item on a shared scale, with grey bands behind. */
export function Bullet({ data, yfmt = (v) => String(v) }: { data: BulletData; yfmt?: (v: number) => string }) {
  const wrap = useRef<HTMLDivElement>(null)
  const [w, setW] = useState(520)
  useEffect(() => {
    if (!wrap.current) return
    const ro = new ResizeObserver((es) => setW(es[0].contentRect.width))
    ro.observe(wrap.current)
    return () => ro.disconnect()
  }, [])
  const [hover, setHover] = useState<number | null>(null)
  const max = bulletMax(data)
  const labelW = Math.min(Math.max(4, ...data.rows.map((r) => r.label.length)) * 6.4 + 8, w * 0.32)
  // the longest "value unit ▸" at 11px mono (about 6.7px a character)
  const chars = Math.max(4, ...data.rows.map((r) => yfmt(r.value).length)) + (data.unit ? data.unit.length + 1 : 0) + 2
  const valueW = Math.min(chars * 6.7 + 8, w * 0.32)
  const h = data.rows.length * ROW_H
  const hv = hover != null ? data.rows[hover] : null

  if (!data.rows.length) {
    return <div style={{ color: 'var(--text-faint)', fontSize: 13, textAlign: 'center', padding: 16 }}>No data</div>
  }
  return (
    <div ref={wrap} style={{ width: '100%', position: 'relative' }}>
      <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} style={{ display: 'block' }} data-testid="bullet">
        {data.rows.map((r, i) => (
          <g key={r.label + i} transform={`translate(0 ${i * ROW_H})`}>
            <Row row={r} max={max} w={w} labelW={labelW} valueW={valueW} lowerIsBetter={!!data.lowerIsBetter}
              yfmt={yfmt} unit={data.unit} on={hover === i} onHover={(on) => setHover(on ? i : null)} />
          </g>
        ))}
      </svg>
      {hv && (
        <div role="tooltip" style={{ position: 'absolute', left: labelW, top: (hover! + 1) * ROW_H, zIndex: 2,
          background: 'var(--gray-900)', color: '#fff', padding: '6px 9px', borderRadius: 8, fontSize: 11,
          pointerEvents: 'none', boxShadow: 'var(--shadow-pop)' }}>
          <div style={{ opacity: 0.7, marginBottom: 2 }}>{hv.label}</div>
          <div className="mono">{yfmt(hv.value)} {data.unit}</div>
          {hv.target != null && (
            <div className="mono" style={{ opacity: 0.85 }}>
              target {yfmt(hv.target)} · {hv.value - hv.target >= 0 ? '+' : '−'}{yfmt(Math.abs(hv.value - hv.target))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
