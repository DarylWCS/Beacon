import { describe, it, expect } from 'vitest'
import tokens from './tokens.css?raw'
import globals from './globals.css?raw'

describe('tokens.css', () => {
  it('defines the Tint defaults', () => {
    expect(tokens).toContain('--accent: #5b5bd6')
    expect(tokens).toContain('--radius: 28px')
    expect(tokens).toContain('--radius-sm: 6px')
    expect(tokens).toContain('--shadow-card: none')
    expect(tokens).toContain('--rail-w: 210px')
    expect(tokens).toContain('--gray-900: #1b1b25')
    expect(tokens).toContain('--data: var(--gray-800)')
  })
  it('derives the other accent tokens and the page background from --accent', () => {
    expect(tokens).toContain('--accent-soft: color-mix(in srgb, var(--accent) 14%, #fff)')
    expect(tokens).toContain('--bg: color-mix(in srgb, var(--accent) 10%, #fff)')
    expect(tokens).toContain('--accent-ring: var(--accent)')
  })
  it('keeps red, amber and green independent of the accent', () => {
    const status = [...tokens.matchAll(/--(?:pos|neg|warn)[a-z-]*: ([^;]+);/g)].map((m) => m[1])
    expect(status).toHaveLength(9)
    for (const v of status) expect(v).toMatch(/^#[0-9a-f]{6}$/)
  })
  it('ships one theme, with the density override', () => {
    expect(tokens).not.toContain('[data-theme')
    expect(tokens).not.toContain('--label-')
    expect(tokens).toContain('[data-density="compact"]')
  })
  it('defines the text sizes', () => {
    for (const t of ['--fs-xs: 11px', '--fs-sm: 12px', '--fs-md: 14px', '--fs-insight: 16px', '--fs-lg: 18px', '--fs-title: 32px', '--fs-kpi: 40px', '--fs-headline: 60px']) {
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
