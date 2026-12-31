import { describe, it, expect, beforeEach } from 'vitest'
import { ACCENT_PRESETS, ACCENT_STORAGE_KEY, DEFAULT_ACCENT, accentOf, accentText, applyTheme, looksLikeWarning, onAccent } from './theme'

const root = document.documentElement

describe('applyTheme', () => {
  beforeEach(() => {
    root.removeAttribute('data-density')
    root.style.cssText = ''
    localStorage.clear()
  })

  it('sets the density attribute', () => {
    applyTheme({ density: 'compact', accent: DEFAULT_ACCENT })
    expect(root.getAttribute('data-density')).toBe('compact')
  })

  it('sets the colour and its text colour, and remembers it for the next load', () => {
    applyTheme({ density: 'comfortable', accent: '#FFE600' })
    expect(root.style.getPropertyValue('--accent')).toBe('#FFE600')
    expect(root.style.getPropertyValue('--on-accent')).toBe('#1B1B25')
    expect(root.style.getPropertyValue('--accent-text')).toBe('var(--accent-strong)')
    expect(localStorage.getItem(ACCENT_STORAGE_KEY)).toBe('#FFE600')
  })

  it('falls back to the default for an empty or non-hex value', () => {
    for (const bad of ['', 'oklch(0.58 0.15 252)', '#fff']) {
      applyTheme({ density: 'comfortable', accent: bad })
      expect(root.style.getPropertyValue('--accent')).toBe(DEFAULT_ACCENT)
    }
  })
})

describe('colour helpers', () => {
  it('normalises a stored hex', () => {
    expect(accentOf('0e8f8a')).toBe('#0E8F8A')
  })
  it('puts white on dark colours and near-black on bright ones', () => {
    expect(onAccent('#5B5BD6')).toBe('#fff')
    expect(onAccent('#0A0A2A')).toBe('#fff')
    expect(onAccent('#E5700F')).toBe('#1B1B25')
    expect(onAccent('nonsense')).toBe('#fff')
  })
  it('uses the colour itself as text only when it reads on white', () => {
    for (const c of [DEFAULT_ACCENT, '#0A0A2A', '#767676']) expect(accentText(c)).toBe('var(--accent)')
    for (const c of ['#777777', '#F5C400', '#2B7FFF']) expect(accentText(c)).toBe('var(--accent-strong)')
  })
  it('names every preset once and starts with the default', () => {
    expect(ACCENT_PRESETS[0].hex).toBe(DEFAULT_ACCENT)
    expect(new Set(ACCENT_PRESETS.map((p) => p.name)).size).toBe(ACCENT_PRESETS.length)
  })
  it('gives every preset at least 4.5:1 for the text on it', () => {
    const lum = (hex: string) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
      .map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4))
      .reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0)
    for (const { hex } of ACCENT_PRESETS) {
      const [a, b] = [lum(hex), lum(onAccent(hex) === '#fff' ? '#ffffff' : '#1B1B25')].sort((x, y) => y - x)
      expect((a + 0.05) / (b + 0.05), hex).toBeGreaterThanOrEqual(4.5)
    }
  })
  it('knows red and amber from other hues, pastels and near-blacks', () => {
    for (const c of ['#D0362D', '#D9930A', '#FF0000', '#A3211B']) expect(looksLikeWarning(c)).toBe(true)
    for (const c of ['#5B5BD6', '#0D827E', '#C93C95', '#2B7FFF', '#227744', '#FBE4E2', '#2A0A0A', '#888888']) {
      expect(looksLikeWarning(c)).toBe(false)
    }
  })
})
