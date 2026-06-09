import type { DonutSegment } from '../../types/card'

export function Donut({ segments, size = 132 }: { segments: DonutSegment[]; size?: number }) {
  const total = segments.reduce((a, s) => a + s.value, 0)
  const R = size / 2, r = R - 13, cx = R, cy = R
  const cols = ['var(--accent)', 'oklch(0.66 0.12 235)', 'oklch(0.74 0.10 215)', 'var(--gray-300)', 'oklch(0.70 0.11 255)']
  let a0 = -Math.PI / 2
  const arcs = segments.map((s, i) => {
    const frac = s.value / total
    const a1 = a0 + frac * Math.PI * 2
    const large = frac > 0.5 ? 1 : 0
    const p = (ang: number, rad: number) => [cx + Math.cos(ang) * rad, cy + Math.sin(ang) * rad] as const
    const [x0, y0] = p(a0, R - 1), [x1, y1] = p(a1, R - 1)
    const [xi1, yi1] = p(a1, r), [xi0, yi0] = p(a0, r)
    const d = `M ${x0} ${y0} A ${R - 1} ${R - 1} 0 ${large} 1 ${x1} ${y1} L ${xi1} ${yi1} A ${r} ${r} 0 ${large} 0 ${xi0} ${yi0} Z`
    a0 = a1
    return { d, col: cols[i % cols.length], s }
  })
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 16, flexWrap: 'wrap' }}>
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} style={{ flex: 'none' }}>
        {arcs.map((a, i) => <path key={i} d={a.d} fill={a.col} stroke="var(--surface)" strokeWidth="1.5" />)}
        <text x={cx} y={cy - 2} textAnchor="middle" fontSize="20" fontWeight="700" fill="var(--text)" fontFamily="var(--font-ui)">{total}%</text>
        <text x={cx} y={cy + 15} textAnchor="middle" fontSize="9.5" fill="var(--text-faint)" fontFamily="var(--font-mono)">TOTAL</text>
      </svg>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 7, minWidth: 120 }}>
        {arcs.map((a, i) => (
          <div key={i} style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12.5 }}>
            <span style={{ width: 9, height: 9, borderRadius: 3, background: a.col, flex: 'none' }} />
            <span style={{ color: 'var(--text-soft)', flex: 1 }}>{a.s.name}</span>
            <span className="mono" style={{ fontWeight: 600 }}>{a.s.value}%</span>
          </div>
        ))}
      </div>
    </div>
  )
}
