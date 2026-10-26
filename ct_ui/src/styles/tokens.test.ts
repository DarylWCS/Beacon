import { describe, it, expect } from 'vitest'
import tokens from './tokens.css?raw'
import globals from './globals.css?raw'

describe('tokens.css', () => {
  it('defines the calm defaults', () => {
    expect(tokens).toContain('--accent: oklch(0.58 0.15 252)')
    expect(tokens).toContain('--radius: 8px')
    expect(tokens).toContain('--radius-sm: 6px')
    expect(tokens).toContain('--shadow-card: none')
    expect(tokens).toContain('--nav-h: 52px')
    expect(tokens).toContain('--gray-900: #161d27')
  })
  it('ships one theme, with the density override', () => {
    expect(tokens).not.toContain('[data-theme')
    expect(tokens).not.toContain('--label-')
    expect(tokens).toContain('[data-density="compact"]')
  })
  it('defines the six text sizes', () => {
    for (const t of ['--fs-xs: 11px', '--fs-sm: 12px', '--fs-md: 13px', '--fs-insight: 15px', '--fs-lg: 17px', '--fs-kpi: 32px']) {
      expect(tokens).toContain(t)
    }
  })
})

describe('globals.css', () => {
  it('ports the keyframes and utility classes', () => {
    for (const kf of ['pop-in', 'fade-in', 'slide-in-right', 'card-land', 'pulse-ring', 'shimmer', 'dot-bounce']) {
      expect(globals).toContain(`@keyframes ${kf}`)
    }
    expect(globals).not.toContain('.eyebrow')
    expect(globals).toContain('.skeleton')
  })
})
