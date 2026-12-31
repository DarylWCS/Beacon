import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { PageHead } from './PageHead'

describe('PageHead', () => {
  it('shows the label line, one h1 and the buttons', () => {
    render(<PageHead label="Alerts · 3 unread" title="Three alerts need a decision."><button>Go</button></PageHead>)
    expect(screen.getByText('Alerts · 3 unread')).toHaveClass('label-line')
    expect(screen.getByRole('heading', { level: 1, name: 'Three alerts need a decision.' })).toHaveStyle({ fontSize: '40px' })
    expect(screen.getByRole('button', { name: 'Go' })).toBeInTheDocument()
  })
  it('takes the page’s heading size, and has no button area without buttons', () => {
    const { container } = render(<PageHead label="x" title="Good morning." size={46} />)
    expect(screen.getByRole('heading')).toHaveStyle({ fontSize: '46px' })
    expect(container.querySelector('.page-heading-tools')).toBeNull()
  })
})
