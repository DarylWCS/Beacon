import { describe, it, expect } from 'vitest'
import { render, fireEvent, screen } from '@testing-library/react'
import { Bullet } from './Bullet'
import { bandSegments, bulletMax } from '../../lib/chartMath'
import type { BulletData } from '../../types/card'

const DATA: BulletData = {
  unit: 'shippers',
  rows: [
    { label: '01', value: 80, target: 100, bands: [60, 90] },
    { label: '02', value: 130, target: 100, bands: [60, 90], rag: 'green' },
  ],
}

describe('Bullet', () => {
  it('draws one row per item on one scale, the target on top of the value', () => {
    const { container } = render(<Bullet data={DATA} />)
    const rows = container.querySelectorAll('[data-row]')
    expect(rows).toHaveLength(2)
    for (const row of rows) {
      const kids = [...row.children]
      const value = kids.findIndex((k) => k.getAttribute('data-testid') === 'bullet-value')
      const target = kids.findIndex((k) => k.getAttribute('data-testid') === 'bullet-target')
      expect(target).toBeGreaterThan(value)            // drawn last, so it is on top
    }
    expect(container.querySelectorAll('[data-band]')).toHaveLength(6)
    const [a, b] = [...container.querySelectorAll('[data-testid="bullet-value"]')].map((r) => Number(r.getAttribute('data-width')))
    expect(b / a).toBeCloseTo(130 / 80, 1)             // the same scale for both rows
  })

  it('colours only a breached value bar; a good one and the bands are not', () => {
    const { container } = render(<Bullet data={{ ...DATA, rows: [...DATA.rows, { label: '03', value: 50, rag: 'red' }] }} />)
    const bars = container.querySelectorAll('[data-testid="bullet-value"]')
    expect(bars[0].getAttribute('fill')).toBe('var(--data-strong)')
    expect(bars[1].getAttribute('fill')).toBe('var(--data-strong)')
    expect(bars[2].getAttribute('fill')).toBe('var(--neg-bar)')
    for (const band of container.querySelectorAll('[data-band]')) expect(band.getAttribute('fill')).toMatch(/--band-/)
  })

  it('clips a value past the scale and marks it', () => {
    render(<Bullet data={{ ...DATA, max: 100 }} />)
    expect(screen.getByText(/130/).textContent).toContain('▸')
  })

  it('shows value, target and variance on hover', () => {
    const { container } = render(<Bullet data={DATA} />)
    fireEvent.mouseEnter(container.querySelector('[data-row="01"]')!)
    expect(screen.getByRole('tooltip')).toHaveTextContent('target 100 · −20')
  })

  it('renders at narrow and wide card widths', () => {
    for (const width of [320, 1200]) {
      const { container, unmount } = render(<div style={{ width }}><Bullet data={DATA} /></div>)
      expect(container.querySelector('[data-testid="bullet"]')).toBeInTheDocument()
      unmount()
    }
  })
})

describe('bullet scale and bands', () => {
  it('scales to 1.1 x the largest value or target', () => {
    expect(bulletMax(DATA)).toBeCloseTo(143)
    expect(bulletMax({ ...DATA, max: 200 })).toBe(200)
  })
  it('orders bands poor to good, reversed when lower is better', () => {
    expect(bandSegments([90, 60], 100).map((s) => s.fill)).toEqual(['var(--band-poor)', 'var(--band-mid)', 'var(--band-good)'])
    expect(bandSegments([90, 60], 100, true).map((s) => s.fill)).toEqual(['var(--band-good)', 'var(--band-mid)', 'var(--band-poor)'])
    expect(bandSegments(undefined, 100)).toEqual([])
  })
})
