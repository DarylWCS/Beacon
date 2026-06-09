import { describe, it, expect, beforeEach } from 'vitest'
import { applyTheme } from './theme'

describe('applyTheme', () => {
  beforeEach(() => {
    document.documentElement.removeAttribute('data-theme')
    document.documentElement.removeAttribute('data-density')
    document.documentElement.style.cssText = ''
  })

  it('sets theme + density attributes and the accent var', () => {
    applyTheme({ theme: 'precise', accent: 'oklch(0.58 0.15 252)', density: 'compact' })
    const root = document.documentElement
    expect(root.getAttribute('data-theme')).toBe('precise')
    expect(root.getAttribute('data-density')).toBe('compact')
    expect(root.style.getPropertyValue('--accent')).toBe('oklch(0.58 0.15 252)')
  })

  it('derives the accent family from the default blue (matches design tokens)', () => {
    applyTheme({ theme: 'calm', accent: 'oklch(0.58 0.15 252)', density: 'comfortable' })
    const root = document.documentElement
    expect(root.style.getPropertyValue('--accent-strong')).toBe('oklch(0.5 0.15 252)')
    expect(root.style.getPropertyValue('--accent-soft')).toBe('oklch(0.95 0.03 252)')
    expect(root.style.getPropertyValue('--accent-softer')).toBe('oklch(0.975 0.018 252)')
    expect(root.style.getPropertyValue('--accent-ring')).toBe('oklch(0.58 0.15 252 / 0.3)')
  })

  it('clamps accent-strong lightness to a 0.4 floor', () => {
    applyTheme({ theme: 'calm', accent: 'oklch(0.42 0.1 250)', density: 'comfortable' })
    // 0.42 - 0.08 = 0.34, clamped up to 0.4
    expect(document.documentElement.style.getPropertyValue('--accent-strong')).toBe('oklch(0.4 0.1 250)')
  })

  it('ignores a non-oklch accent gracefully', () => {
    applyTheme({ theme: 'calm', accent: '#2f5fd0', density: 'comfortable' })
    expect(document.documentElement.style.getPropertyValue('--accent')).toBe('#2f5fd0')
    expect(document.documentElement.style.getPropertyValue('--accent-strong')).toBe('')
  })
})
