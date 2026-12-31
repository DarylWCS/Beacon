import { describe, it, expect } from 'vitest'
import { render } from '@testing-library/react'
import { HBarChart } from './HBarChart'
import { BarCard } from '../cards/BarCard'

describe('HBarChart', () => {
  it('sorts largest first with full labels, a target line and RAG colours', () => {
    const { container, getByTestId } = render(
      <HBarChart labels={['Short', 'A rather long trader name']} values={[10, 40]} sort="desc" target={25}
        rag={['red', null]} />)
    const bars = [...container.querySelectorAll('[data-bar]')]
    expect(bars.map((g) => g.getAttribute('data-bar'))).toEqual(['A rather long trader name', 'Short'])
    expect(getByTestId('bar-target')).toBeInTheDocument()
    const fill = (g: Element) => g.querySelector('[data-testid="bar-fill"]')!.getAttribute('fill')
    expect(fill(bars[1])).toBe('var(--neg-bar)')         // "Short" keeps its red after sorting
    expect(fill(bars[0])).toBe('var(--data)')
  })
})

describe('BarCard orientation', () => {
  it('a card saved before horizontal existed still draws vertically', () => {
    const { container } = render(<BarCard data={{ labels: ['a', 'b'], values: [1, 2] }} />)
    expect(container.querySelector('[data-testid="hbar"]')).toBeNull()
  })
  it('draws across when the binding says so', () => {
    const { getByTestId } = render(<BarCard data={{ labels: ['a', 'b'], values: [1, 2], horizontal: true, sort: 'desc' }} />)
    expect(getByTestId('hbar')).toBeInTheDocument()
  })
})
