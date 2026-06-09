import { describe, it, expect } from 'vitest'
import { render } from '@testing-library/react'
import { Icon, ICON_PATHS } from './Icon'

describe('Icon', () => {
  it('renders the svg path for a known name', () => {
    const { container } = render(<Icon name="truck" />)
    const path = container.querySelector('path')
    expect(path?.getAttribute('d')).toBe(ICON_PATHS.truck)
    expect(container.querySelector('svg')?.getAttribute('aria-hidden')).toBe('true')
  })
  it('honors size and stroke props', () => {
    const { container } = render(<Icon name="check" size={20} stroke={3} />)
    const svg = container.querySelector('svg')!
    expect(svg.getAttribute('width')).toBe('20')
    expect(svg.getAttribute('stroke-width')).toBe('3')
  })
  it('renders nothing breaking for an unknown name', () => {
    const { container } = render(<Icon name={'nope' as never} />)
    expect(container.querySelector('path')?.getAttribute('d')).toBeNull()
  })
})
