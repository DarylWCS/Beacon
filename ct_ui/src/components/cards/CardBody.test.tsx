import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { CardBody } from './CardBody'
import type { Card } from '../../types/card'

function card(type: Card['type'], data: Card['data']): Card {
  return { id: 'c1', key: 'k', type, title: 'T', span: type === 'kpi' || type === 'donut' ? 1 : 2, position: 0, data }
}

describe('CardBody', () => {
  it('routes kpi → value', () => {
    render(<CardBody card={card('kpi', { value: '94.2', unit: '%', delta: 1, deltaLabel: 'x', spark: [1, 2], good: 'up', foot: 'f' })} />)
    expect(screen.getByText('94.2')).toBeInTheDocument()
  })
  it('routes donut → total', () => {
    render(<CardBody card={card('donut', { segments: [{ name: 'A', value: 60 }, { name: 'B', value: 40 }] })} />)
    expect(screen.getByText('100%')).toBeInTheDocument()
  })
  it('routes table → cell', () => {
    render(<CardBody card={card('table', { cols: [{ k: 'a', label: 'A' }], rows: [{ a: 'hello' }] })} />)
    expect(screen.getByText('hello')).toBeInTheDocument()
  })
  it('routes form → submit button', () => {
    render(<CardBody card={card('form', { submitLabel: 'Go', fields: [] })} />)
    expect(screen.getByRole('button', { name: 'Go' })).toBeInTheDocument()
  })
})
