import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ActionRow } from './ActionRow'

describe('ActionRow', () => {
  it('makes the first button the main one and reports the label clicked', async () => {
    const onAction = vi.fn()
    render(<ActionRow labels={['Expedite PO', 'Notify planner']} onAction={onAction} />)
    expect(screen.getByRole('button', { name: 'Expedite PO' })).toHaveClass('btn-primary')
    const second = screen.getByRole('button', { name: 'Notify planner' })
    expect(second).toHaveClass('btn-outline')
    await userEvent.click(second)
    expect(onAction.mock.calls).toEqual([['Notify planner']])
  })
  it('renders nothing without labels', () => {
    const { container } = render(<ActionRow labels={[]} onAction={vi.fn()} />)
    expect(container).toBeEmptyDOMElement()
  })
})
