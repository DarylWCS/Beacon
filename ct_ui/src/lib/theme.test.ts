import { describe, it, expect, beforeEach } from 'vitest'
import { applyTheme } from './theme'

describe('applyTheme', () => {
  beforeEach(() => {
    document.documentElement.removeAttribute('data-theme')
    document.documentElement.removeAttribute('data-density')
    document.documentElement.style.cssText = ''
  })

  it('sets the density attribute', () => {
    applyTheme({ density: 'compact' })
    expect(document.documentElement.getAttribute('data-density')).toBe('compact')
  })

  it('clears a theme and accent an older build left on <html>', () => {
    const root = document.documentElement
    root.setAttribute('data-theme', 'precise')
    root.style.setProperty('--accent', 'oklch(0.55 0.13 215)')
    root.style.setProperty('--accent-strong', 'oklch(0.47 0.13 215)')
    applyTheme({ density: 'comfortable' })
    expect(root.hasAttribute('data-theme')).toBe(false)
    expect(root.style.getPropertyValue('--accent')).toBe('')
    expect(root.style.getPropertyValue('--accent-strong')).toBe('')
  })
})
