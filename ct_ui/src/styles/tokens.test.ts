import { describe, it, expect } from 'vitest'
import tokens from './tokens.css?raw'
import globals from './globals.css?raw'

describe('tokens.css', () => {
  it('defines the calm defaults', () => {
    expect(tokens).toContain('--accent: oklch(0.58 0.15 252)')
    expect(tokens).toContain('--radius: 8px')
    expect(tokens).toContain('--radius-sm: 6px')
    expect(tokens).toContain('--shadow-card: none')
    expect(tokens).toContain('--nav-h: 58px')
    expect(tokens).toContain('--gray-900: #161d27')
  })
  it('defines all three themes and the density override', () => {
    expect(tokens).toContain('[data-theme="precise"]')
    expect(tokens).toContain('[data-theme="soft"]')
    expect(tokens).toContain('[data-density="compact"]')
    expect(tokens).toContain('--radius: 5px')   // precise
    expect(tokens).toContain('--radius: 18px')  // soft
  })
})

describe('globals.css', () => {
  it('ports the keyframes and utility classes', () => {
    for (const kf of ['pop-in', 'fade-in', 'slide-in-right', 'card-land', 'pulse-ring', 'shimmer', 'dot-bounce']) {
      expect(globals).toContain(`@keyframes ${kf}`)
    }
    expect(globals).toContain('.eyebrow')
    expect(globals).toContain('.skeleton')
  })
})
