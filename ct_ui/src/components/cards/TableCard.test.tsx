import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { TableCard } from './TableCard'
import type { TableData } from '../../types/card'

const DATA: TableData = {
  cols: [
    { k: 'sku', label: 'SKU', mono: true },
    { k: 'name', label: 'Product' },
    { k: 'trend', label: '7d', align: 'right', type: 'spark' },
    { k: 'status', label: 'Stock', type: 'pill' },
  ],
  rows: [
    { sku: 'SKU-4821', name: 'Cordless Drill', trend: [1, 3, 2, 5], status: ['ok', 'In stock'] },
    { sku: 'SKU-9402', name: 'Tarp', trend: [5, 2, 1], status: ['out', 'Backorder'] },
  ],
}

describe('TableCard', () => {
  it('renders column headers and row cells', () => {
    render(<TableCard data={DATA} />)
    expect(screen.getByText('SKU')).toBeInTheDocument()
    expect(screen.getByText('SKU-4821')).toBeInTheDocument()
    expect(screen.getByText('Cordless Drill')).toBeInTheDocument()
  })
  it('renders status cells as a pale pill, and spark cells as svg', () => {
    const { container } = render(<TableCard data={DATA} />)
    expect(screen.getByText('In stock').closest('[data-status="ok"]')).toBeInTheDocument()
    expect(screen.getByText('Backorder').closest('[data-status="out"]')).toBeInTheDocument()
    expect(screen.getByText('In stock')).toHaveClass('pill-pos')
    expect(screen.getByText('Backorder')).toHaveClass('pill-neg')
    expect(container.querySelectorAll('svg').length).toBe(2)
  })
})
