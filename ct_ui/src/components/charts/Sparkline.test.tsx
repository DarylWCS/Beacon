import { describe, it, expect } from 'vitest'
import { render } from '@testing-library/react'
import { Sparkline } from './Sparkline'

describe('Sparkline', () => {
  it('renders an area fill path, a line path, and an end dot by default', () => {
    const { container } = render(<Sparkline values={[1, 5, 3, 8, 4]} />)
    expect(container.querySelectorAll('path')).toHaveLength(2) // area + line
    expect(container.querySelector('circle')).toBeInTheDocument()
    expect(container.querySelector('linearGradient')).toBeInTheDocument()
  })
  it('omits the area fill when fill=false', () => {
    const { container } = render(<Sparkline values={[1, 2, 3]} fill={false} />)
    expect(container.querySelectorAll('path')).toHaveLength(1) // line only
  })
  it('honors width/height', () => {
    const { container } = render(<Sparkline values={[1, 2]} w={56} h={20} />)
    const svg = container.querySelector('svg')!
    expect(svg.getAttribute('width')).toBe('56')
    expect(svg.getAttribute('height')).toBe('20')
  })
})
