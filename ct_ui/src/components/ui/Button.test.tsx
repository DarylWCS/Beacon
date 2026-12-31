import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Button } from './Button'
import { IconButton } from './IconButton'

describe('Button', () => {
  it('defaults to the primary variant', () => {
    render(<Button>Add card</Button>)
    expect(screen.getByRole('button', { name: 'Add card' })).toHaveClass('btn-primary')
  })
  it('applies variant and size classes', () => {
    render(<Button variant="ghost" size="sm">x</Button>)
    const btn = screen.getByRole('button', { name: 'x' })
    expect(btn).toHaveClass('btn-ghost', 'sm')
  })
  it('has the dark and text variants and the large size', () => {
    render(<><Button variant="dark" size="lg">Send</Button><Button variant="text">Show the SQL</Button></>)
    expect(screen.getByRole('button', { name: 'Send' })).toHaveClass('btn-dark', 'lg')
    const text = screen.getByRole('button', { name: 'Show the SQL' })
    expect(text).toHaveClass('btn-text')
    expect(text).not.toHaveClass('md')
  })
  it('fires onClick', async () => {
    const onClick = vi.fn()
    render(<Button onClick={onClick}>go</Button>)
    await userEvent.click(screen.getByRole('button', { name: 'go' }))
    expect(onClick).toHaveBeenCalledOnce()
  })
})

describe('IconButton', () => {
  it('exposes an accessible label and renders the icon', () => {
    const { container } = render(<IconButton name="settings" label="Settings" />)
    const btn = screen.getByRole('button', { name: 'Settings' })
    expect(btn).toHaveClass('icon-btn')
    expect(container.querySelector('svg')).toBeInTheDocument()
  })
})
