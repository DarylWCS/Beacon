import { BarChart } from '../charts/BarChart'
import { HBarChart } from '../charts/HBarChart'
import { sortBars } from '../../lib/chartMath'
import { formatterFor } from '../../lib/format'
import type { BarData } from '../../types/card'

export function BarCard({ data }: { data: BarData }) {
  const yfmt = formatterFor(data.yfmt)
  if (data.horizontal) {
    return <HBarChart labels={data.labels} values={data.values} yfmt={yfmt} sort={data.sort}
      target={data.target} rag={data.rag} accent={data.accent} />
  }
  if (data.sort && data.sort !== 'none') {
    const rows = sortBars(data.labels, data.values, data.rag, data.sort)
    return <BarChart labels={rows.map((r) => r.label)} values={rows.map((r) => r.value)} yfmt={yfmt}
      target={data.target} rag={data.rag ? rows.map((r) => r.rag) : undefined} />
  }
  return <BarChart labels={data.labels} values={data.values} yfmt={yfmt} target={data.target} rag={data.rag} />
}
