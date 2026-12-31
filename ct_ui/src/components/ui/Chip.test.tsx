import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Chip } from './Chip'

describe('Chip', () => {
  it('says whether it is the chosen one', () => {
    render(<><Chip pressed>All</Chip><Chip pressed={false}>High</Chip></>)
    expect(screen.getByRole('button', { name: 'All', pressed: true })).toHaveClass('chip')
    expect(screen.getByRole('button', { name: 'High', pressed: false })).toBeInTheDocument()
  })
  it('fires onClick', async () => {
    const onClick = vi.fn()
    render(<Chip pressed={false} onClick={onClick}>Low</Chip>)
    await userEvent.click(screen.getByRole('button', { name: 'Low' }))
    expect(onClick).toHaveBeenCalledOnce()
  })
})
