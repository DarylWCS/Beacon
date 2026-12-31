export type Density = 'comfortable' | 'compact'

export interface ThemeOptions {
  density: Density
  accent: string
}

export const DEFAULT_ACCENT = '#1D4ED8'
export const ACCENT_PRESETS = [
  { name: 'Blue', hex: DEFAULT_ACCENT },
  { name: 'Ocean', hex: '#0B5CAD' },
  { name: 'Indigo', hex: '#3730A3' },
  { name: 'Teal', hex: '#0E6B8C' },
  { name: 'Violet', hex: '#5B5BD6' },
  { name: 'Sea green', hex: '#0D827E' },
  { name: 'Pink', hex: '#C93C95' },
  { name: 'Orange', hex: '#E5700F' },
  { name: 'Sky', hex: '#2B7FFF' },
] as const

/** Where the last colour is kept so index.html can set it before the first paint. */
export const ACCENT_STORAGE_KEY = 'beacon.accent'

/** The stored colour as `#RRGGBB`, or the default when it is empty or not a 6-digit hex
 *  (rows from before the picker hold an oklch() value). */
export function accentOf(stored: string | null | undefined): string {
  const m = /^#?([0-9a-f]{6})$/i.exec(stored ?? '')
  return m ? '#' + m[1].toUpperCase() : DEFAULT_ACCENT
}

/** WCAG relative luminance, 0 to 1, or null when the value is not a 6-digit hex. */
function luminance(hex: string): number | null {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex ?? '')
  if (!m) return null
  const n = parseInt(m[1], 16)
  const f = (v: number) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4 }
  return 0.2126 * f(n >> 16) + 0.7152 * f((n >> 8) & 255) + 0.0722 * f(n & 255)
}

/** Text colour for the user's colour: white, or near-black when that colour is bright. */
export function onAccent(hex: string): string {
  return (luminance(hex) ?? 0) > 0.22 ? '#1B1B25' : '#fff'
}

/** The user's colour as text on white: itself at 4.5:1 or better, else the darker shade
 *  tokens.css mixes from it. */
export function accentText(hex: string): string {
  return 1.05 / ((luminance(hex) ?? 0) + 0.05) >= 4.5 ? 'var(--accent)' : 'var(--accent-strong)'
}

/** Whether a colour could be taken for the red or amber status colours: a strong hue from
 *  red to yellow. Greys, pastels and near-blacks do not read as a warning. */
export function looksLikeWarning(hex: string): boolean {
  const n = parseInt(accentOf(hex).slice(1), 16)
  const r = n >> 16, g = (n >> 8) & 255, b = n & 255
  const max = Math.max(r, g, b), d = max - Math.min(r, g, b)
  if (max < 100 || d / max < 0.45) return false
  const hue = max === r ? (60 * ((g - b) / d) + 360) % 360
    : max === g ? 60 * ((b - r) / d) + 120 : 60 * ((r - g) / d) + 240
  return hue >= 345 || hue <= 52
}

/** Put the user's colour on <html>. tokens.css derives every other accent token from it. */
export function applyAccent(stored: string | null | undefined): void {
  const accent = accentOf(stored)
  const style = document.documentElement.style
  style.setProperty('--accent', accent)
  style.setProperty('--on-accent', onAccent(accent))
  style.setProperty('--accent-text', accentText(accent))
}

/** Apply the saved density and colour on <html>, and remember the colour for the next load.
 *  The theme and dot-grid preferences the API still stores are not used. */
export function applyTheme({ density, accent }: ThemeOptions): void {
  document.documentElement.setAttribute('data-density', density)
  applyAccent(accent)
  try { localStorage.setItem(ACCENT_STORAGE_KEY, accentOf(accent)) } catch { /* storage blocked */ }
}
