import { StackedBar } from '../charts/StackedBar'
import { formatterFor } from '../../lib/format'
import type { StackedBarData } from '../../types/card'

export function StackedBarCard({ data }: { data: StackedBarData }) {
  return <StackedBar data={data} yfmt={formatterFor(data.yfmt)} />
}
