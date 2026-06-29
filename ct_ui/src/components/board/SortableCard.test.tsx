import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { DndContext } from '@dnd-kit/core'
import { SortableContext } from '@dnd-kit/sortable'
import { SortableCard } from './SortableCard'
import type { Card } from '../../types/card'

const CARD: Card = {
  id: 'k1', key: 'otd', type: 'kpi', title: 'On-time delivery', span: 1, position: 0,
  data: { value: '94.2', unit: '%', delta: 1, deltaLabel: 'x', spark: [1, 2], good: 'up', foot: 'f' },
}

function noop() {}

describe('SortableCard', () => {
  it('renders the CardShell with a working drag handle inside dnd context', () => {
    render(
      <DndContext>
        <SortableContext items={['k1']}>
          <SortableCard card={CARD} onExpand={noop} onDuplicate={noop} onRemove={noop} onRefresh={noop} onConnect={noop} onDisconnect={noop} />
        </SortableContext>
      </DndContext>
    )
    expect(screen.getByRole('heading', { name: 'On-time delivery' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Drag to reorder' })).toBeInTheDocument()
  })
})
