import { sparkBarRects } from '../../lib/chartMath'

/** A sparkline as one small bar per point, from a zero line, so a negative point hangs
 *  below it. `lastPartial`: the last point is the period in progress, drawn lighter. */
export function SparkBars({
  values, w = 72, h = 20, color = 'var(--accent)', lastPartial = false,
}: {
  values: number[]
  w?: number
  h?: number
  color?: string
  lastPartial?: boolean
}) {
  if (!values.length) return <svg width={w} height={h} aria-hidden="true" />
  const { bars, zero } = sparkBarRects(values, w, h)
  return (
    <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} style={{ display: 'block' }} data-testid="spark-bars">
      {zero > 0 && zero < h && <line x1={0} x2={w} y1={zero} y2={zero} stroke="var(--border-strong)" strokeWidth="1" />}
      {bars.map((b, i) => (
        <rect key={i} x={b.x} y={b.y} width={b.w} height={b.h} rx="1" fill={color}
          opacity={lastPartial && i === bars.length - 1 ? 0.45 : 1} />
      ))}
    </svg>
  )
}
