import { Donut } from '../charts/Donut'
import type { DonutData } from '../../types/card'

export function DonutCard({ data }: { data: DonutData }) {
  return <Donut segments={data.segments} />
}
