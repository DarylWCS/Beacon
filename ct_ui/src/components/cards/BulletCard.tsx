import { Bullet } from '../charts/Bullet'
import { formatterFor } from '../../lib/format'
import type { BulletData } from '../../types/card'

export function BulletCard({ data }: { data: BulletData }) {
  return <Bullet data={data} yfmt={formatterFor(data.yfmt)} />
}
