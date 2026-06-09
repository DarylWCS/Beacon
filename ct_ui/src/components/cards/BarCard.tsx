import { BarChart } from '../charts/BarChart'
import { formatterFor } from '../../lib/format'
import type { BarData } from '../../types/card'

export function BarCard({ data }: { data: BarData }) {
  return <BarChart labels={data.labels} values={data.values} yfmt={formatterFor(data.yfmt)} />
}
