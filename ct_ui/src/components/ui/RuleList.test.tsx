import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { RuleList } from './RuleList'

describe('RuleList', () => {
  it('is a list of its rows, numbered when ordered', () => {
    const { rerender } = render(<RuleList className="x"><li>a</li><li>b</li></RuleList>)
    expect(screen.getAllByRole('listitem')).toHaveLength(2)
    expect(screen.getByRole('list')).toHaveClass('rule-list', 'x')
    expect(screen.getByRole('list').tagName).toBe('UL')
    rerender(<RuleList ordered><li>a</li></RuleList>)
    expect(screen.getByRole('list').tagName).toBe('OL')
  })
})
