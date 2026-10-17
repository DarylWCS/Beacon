import { Heatmap } from '../charts/Heatmap'
import { formatterFor } from '../../lib/format'
import type { HeatmapData } from '../../types/card'

export function HeatmapCard({ data }: { data: HeatmapData }) {
  return <Heatmap data={data} yfmt={formatterFor(data.yfmt)} />
}
