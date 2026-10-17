import { Waterfall } from '../charts/Waterfall'
import { formatterFor } from '../../lib/format'
import type { WaterfallData } from '../../types/card'

export function WaterfallCard({ data }: { data: WaterfallData }) {
  return <Waterfall data={data} yfmt={formatterFor(data.yfmt)} />
}
