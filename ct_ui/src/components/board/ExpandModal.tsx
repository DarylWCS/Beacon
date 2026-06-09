import { Modal } from '../ui/Modal'
import { CardBody } from '../cards/CardBody'
import type { Card } from '../../types/card'

export function ExpandModal({ card, onClose }: { card: Card; onClose: () => void }) {
  return (
    <Modal open onClose={onClose} title={card.title} subtitle={card.subtitle ?? undefined}>
      <div style={{ transform: card.type === 'kpi' ? 'scale(1.1)' : 'none', transformOrigin: 'top left' }}>
        <CardBody card={card} />
      </div>
    </Modal>
  )
}
