import { LineChart } from '../charts/LineChart'
import { formatterFor } from '../../lib/format'
import type { LineData } from '../../types/card'

export function LineCard({ data }: { data: LineData }) {
  return <LineChart labels={data.labels} series={data.series} yfmt={formatterFor(data.yfmt)} sparse={data.sparse} tipLabels={data.tipLabels}
    partialLast={data.partialLast} />
}
