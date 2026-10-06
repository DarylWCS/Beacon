import { Sparkline } from '../charts/Sparkline'
import { Pill } from '../ui/Pill'
import { Icon } from '../ui/Icon'
import { kpiDeltaSuffix } from '../../lib/format'
import type { KpiData } from '../../types/card'

export function KpiCard({ data }: { data: KpiData }) {
  const up = data.delta >= 0
  const isGood = (data.good === 'up' && up) || (data.good === 'down' && !up)
  const tone = isGood ? 'pos' : 'neg'
  const color = isGood ? 'var(--pos)' : 'var(--neg)'
  const valueColor = data.rag === 'red' ? 'var(--neg)' : data.rag === 'amber' ? 'var(--warn)'
    : data.rag === 'green' ? 'var(--pos)' : undefined
  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%', justifyContent: 'space-between', gap: 12 }}>
      <div style={{ display: 'flex', alignItems: 'flex-end', gap: 10 }}>
        <div className="tnum" data-rag={data.rag ?? undefined}
          style={{ fontSize: 34, fontWeight: 700, letterSpacing: '-0.02em', lineHeight: 1, color: valueColor }}>
          {data.value}
          <span style={{ fontSize: 18, fontWeight: 600, color: 'var(--text-soft)', marginLeft: 2 }}>{data.unit}</span>
        </div>
        <span style={{ marginBottom: 3 }}>
          <Pill tone={tone}>
            <Icon name={up ? 'arrowUp' : 'arrowDown'} size={12} stroke={2.4} />
            <span className="tnum">{Math.abs(data.delta)}{kpiDeltaSuffix(data.value, data.unit)}</span>
          </Pill>
        </span>
      </div>
      <div style={{ marginLeft: -2 }}>
        <Sparkline values={data.spark} w={220} h={40} color={color} />
      </div>
      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, color: 'var(--text-faint)' }}>
        <span>{data.foot}</span>
        <span className="mono">{data.deltaLabel}</span>
      </div>
    </div>
  )
}
