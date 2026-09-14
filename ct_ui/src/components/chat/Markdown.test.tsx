import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { Markdown } from './Markdown'

describe('Markdown', () => {
  it('renders bold and inline code', () => {
    const { container } = render(<Markdown text="There are **220,353** rows in `v_scwt_task`." />)
    expect(container.querySelector('strong')?.textContent).toBe('220,353')
    expect(container.querySelector('code')?.textContent).toBe('v_scwt_task')
  })

  it('renders a bullet list', () => {
    const { container } = render(<Markdown text={'Findings:\n- one\n- two'} />)
    expect(container.querySelectorAll('li')).toHaveLength(2)
  })

  it('renders a numbered list', () => {
    const { container } = render(<Markdown text={'1. first\n2. second'} />)
    expect(container.querySelector('ol')).toBeTruthy()
    expect(container.querySelectorAll('li')).toHaveLength(2)
  })

  it('renders a fenced code block verbatim', () => {
    const { container } = render(<Markdown text={'```\nSELECT 1\nFROM t\n```'} />)
    expect(container.querySelector('pre')?.textContent).toBe('SELECT 1\nFROM t')
  })

  it('renders a table', () => {
    const { container } = render(
      <Markdown text={'| Status | Tasks |\n| --- | --- |\n| C | 220353 |\n| R | 1140 |'} />,
    )
    expect(container.querySelectorAll('th')).toHaveLength(2)
    expect(container.querySelectorAll('tbody tr')).toHaveLength(2)
  })

  it('never produces a live anchor from model text', () => {
    // The text is untrusted; a fabricated URL must not be clickable.
    const { container } = render(
      <Markdown text="See [the docs](http://evil.example/x) and http://also.example" />,
    )
    expect(container.querySelector('a')).toBeNull()
    expect(screen.getByText(/the docs/)).toBeTruthy()
  })

  it('does not render raw html', () => {
    const { container } = render(<Markdown text={'<img src=x onerror=alert(1)>'} />)
    expect(container.querySelector('img')).toBeNull()
    expect(container.textContent).toContain('<img')
  })

  it('does not treat ** inside a code span as bold', () => {
    const { container } = render(<Markdown text="`a ** b`" />)
    expect(container.querySelector('strong')).toBeNull()
    expect(container.querySelector('code')?.textContent).toBe('a ** b')
  })

  it('splits paragraphs on a blank line', () => {
    const { container } = render(<Markdown text={'first para\n\nsecond para'} />)
    expect(container.querySelectorAll('p')).toHaveLength(2)
  })

  it('renders nothing for empty text', () => {
    const { container } = render(<Markdown text="" />)
    expect(container.firstChild).toBeNull()
  })
})
