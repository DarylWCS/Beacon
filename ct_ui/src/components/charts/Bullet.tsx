import { useEffect, useId, useRef, useState } from 'react'
import { bandSegments, barPath, BREACH_BAR, BREACH_TEXT, bulletMax } from '../../lib/chartMath'
import type { BulletData, BulletRow } from '../../types/card'

const ROW_H = 40
const BAND_H = 26
const BAR_H = 12

function Row({ row, max, w, labelW, valueW, lowerIsBetter, yfmt, unit, onHover, on }: {
  row: BulletRow; max: number; w: number; labelW: number; valueW: number; lowerIsBetter: boolean
  yfmt: (v: number) => string; unit: string; onHover: (on: boolean) => void; on: boolean
}) {
  const plotL = labelW, plotR = w - valueW
  const x = (v: number) => plotL + (Math.min(Math.max(v, 0), max) / max) * (plotR - plotL)
  const clipped = row.value > max
  const bar = row.rag ? BREACH_BAR[row.rag] : 'var(--data-strong)'
  const top = (ROW_H - BAND_H) / 2
  const clip = 'bl' + useId().replace(/:/g, '')
  return (
    <g onMouseEnter={() => onHover(true)} onMouseLeave={() => onHover(false)} data-row={row.label}>
      <rect x={0} y={0} width={w} height={ROW_H} fill="transparent" />
      <text x={plotL - 8} y={ROW_H / 2 + 4} textAnchor="end" fontSize="12" fontWeight="600" fill="var(--text)">{row.label}</text>
      <clipPath id={clip}><rect x={plotL} y={top} width={Math.max(0, plotR - plotL)} height={BAND_H} rx="8" /></clipPath>
      <g clipPath={`url(#${clip})`}>
        <rect x={plotL} y={top} width={Math.max(0, plotR - plotL)} height={BAND_H} fill="var(--band-track)" />
      {bandSegments(row.bands, max, lowerIsBetter).map((s, i) => (
        <rect key={i} data-band={i} x={x(s.from)} y={top} width={Math.max(0, x(s.to) - x(s.from))} height={BAND_H} fill={s.fill} />
      ))}
      </g>
      <path data-testid="bullet-value" data-width={x(row.value) - plotL} fill={bar} opacity={on ? 1 : 0.92}
        d={barPath(plotL, (ROW_H - BAR_H) / 2, x(row.value) - plotL, BAR_H, BAR_H / 2, 'right')} />
      {row.target != null && (
        <line data-testid="bullet-target" x1={x(row.target)} x2={x(row.target)} y1={ROW_H / 2 - 11} y2={ROW_H / 2 + 11}
          stroke="var(--gray-900)" strokeWidth="3" />
      )}
      <text x={plotR + 6} y={ROW_H / 2 + 4} fontSize="12" fontWeight="800" fill={row.rag ? BREACH_TEXT[row.rag] : 'var(--text)'} className="tnum">
        {yfmt(row.value)}{unit && <tspan fill="var(--text-faint)" fontWeight="400"> {unit}</tspan>}{clipped ? ' ▸' : ''}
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
  const labelW = Math.min(Math.max(4, ...data.rows.map((r) => r.label.length)) * 7.8 + 10, w * 0.32)
  // the longest "value unit ▸" at 12px bold (about 7.6px a character)
  const chars = Math.max(4, ...data.rows.map((r) => yfmt(r.value).length)) + (data.unit ? data.unit.length + 1 : 0) + 2
  const valueW = Math.min(chars * 7.6 + 8, w * 0.32)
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
          background: 'var(--gray-900)', color: '#fff', padding: '6px 9px', borderRadius: 8, fontSize: 12,
          pointerEvents: 'none', boxShadow: 'var(--shadow-pop)' }}>
          <div style={{ opacity: 0.7, marginBottom: 2 }}>{hv.label}</div>
          <div className="tnum">{yfmt(hv.value)} {data.unit}</div>
          {hv.target != null && (
            <div className="tnum" style={{ opacity: 0.85 }}>
              target {yfmt(hv.target)} · {hv.value - hv.target >= 0 ? '+' : '−'}{yfmt(Math.abs(hv.value - hv.target))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
