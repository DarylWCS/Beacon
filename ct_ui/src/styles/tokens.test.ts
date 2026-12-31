import { describe, it, expect } from 'vitest'
import tokens from './tokens.css?raw'
import globals from './globals.css?raw'

describe('tokens.css', () => {
  it('defines the Daily briefing defaults', () => {
    expect(tokens).toContain('--accent: #1d4ed8')
    expect(tokens).toContain('--radius: 20px')
    expect(tokens).toContain('--radius-sm: 6px')
    expect(tokens).toContain('--shadow-card: none')
    expect(tokens).toContain('--card-border-w: 1px')
    expect(tokens).toContain('--rail-w: 104px')
    expect(tokens).toContain('--text: #0c1a3d')
    expect(tokens).toContain('--border: #cfd6e6')
    expect(tokens).toContain('--gray-900: #1b1b25')
    expect(tokens).toContain('--data: var(--gray-800)')
  })
  it('derives the other accent tokens and the wash from --accent, on a white page', () => {
    expect(tokens).toContain('--accent-soft: color-mix(in srgb, var(--accent) 14%, #fff)')
    expect(tokens).toContain('--wash: color-mix(in srgb, var(--accent) 7%, #fff)')
    expect(tokens).toContain('--accent-text: var(--accent)')
    expect(tokens).toContain('--bg: #ffffff')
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
    for (const t of ['--fs-xs: 11px', '--fs-sm: 12px', '--fs-meta: 13px', '--fs-md: 14px', '--fs-insight: 16px', '--fs-lg: 18px', '--fs-statement: 22px', '--fs-title: 40px', '--fs-kpi: 36px', '--fs-headline: 60px']) {
      expect(tokens).toContain(t)
    }
  })
})

describe('globals.css', () => {
  it('loads the two fonts the tokens name', () => {
    expect(globals).toContain('Space+Grotesk:wght@500;600;700')
    expect(globals).toContain('Inter:wght@400;500;600')
    expect(tokens).toContain('--font-display: "Space Grotesk"')
    expect(tokens).toContain('--font-ui: Inter')
  })
  it('ports the keyframes and utility classes', () => {
    for (const kf of ['pop-in', 'fade-in', 'slide-in-right', 'card-land', 'pulse-ring', 'shimmer', 'dot-bounce']) {
      expect(globals).toContain(`@keyframes ${kf}`)
    }
    expect(globals).not.toContain('.eyebrow')
    expect(globals).toContain('.skeleton')
  })
})
