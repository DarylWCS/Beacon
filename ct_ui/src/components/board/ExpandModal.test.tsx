import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { ExpandModal } from './ExpandModal'
import type { Card } from '../../types/card'

const CARD: Card = {
  id: 'k1', key: 'otd', type: 'kpi', title: 'On-time delivery', subtitle: 'last 14d', span: 1, position: 0,
  data: { value: '94.2', unit: '%', delta: 1.8, deltaLabel: 'vs last wk', spark: [1, 2, 3], good: 'up', foot: '12,840 shipments' },
}

describe('ExpandModal', () => {
  it('renders the card title + body at fullscreen and closes on Escape', () => {
    const onClose = vi.fn()
    render(<ExpandModal card={CARD} onClose={onClose} />)
    expect(screen.getByRole('dialog')).toHaveAccessibleName('On-time delivery')
    expect(screen.getByText('94.2')).toBeInTheDocument()
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(onClose).toHaveBeenCalledOnce()
  })
})
