import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { Statement } from './Statement'

describe('Statement', () => {
  it('renders **bold** as strong and leaves the rest as text', () => {
    const { container } = render(<Statement text="**SKU-9402** runs out in **1.4 days**." />)
    expect([...container.querySelectorAll('strong')].map((s) => s.textContent)).toEqual(['SKU-9402', '1.4 days'])
    expect(container.querySelector('p')).toHaveTextContent('SKU-9402 runs out in 1.4 days.')
  })
  it('colours only the bold text with the tone', () => {
    render(<Statement text="Cover is **1.4 days**" tone="neg" />)
    expect(screen.getByText('1.4 days').getAttribute('style')).toContain('var(--neg)')
    expect(screen.getByText(/Cover is/)).not.toHaveAttribute('style')
  })
  it('shows an unmatched ** and any HTML as they are', () => {
    const { container } = render(<Statement as="span" text="2 ** 3 <b>x</b>" />)
    expect(container.querySelector('span.statement')).toHaveTextContent('2 ** 3 <b>x</b>')
    expect(container.querySelector('strong, b')).toBeNull()
  })
})
