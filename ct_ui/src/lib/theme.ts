export type Density = 'comfortable' | 'compact'

export interface ThemeOptions {
  density: Density
  accent: string
}

export const DEFAULT_ACCENT = '#5B5BD6'
export const ACCENT_PRESETS = [
  { name: 'Indigo', hex: DEFAULT_ACCENT },
  { name: 'Teal', hex: '#0D827E' },
  { name: 'Pink', hex: '#C93C95' },
  { name: 'Orange', hex: '#E5700F' },
  { name: 'Blue', hex: '#2B7FFF' },
] as const

/** Where the last colour is kept so index.html can set it before the first paint. */
export const ACCENT_STORAGE_KEY = 'beacon.accent'

/** The stored colour as `#RRGGBB`, or the default when it is empty or not a 6-digit hex
 *  (rows from before the picker hold an oklch() value). */
export function accentOf(stored: string | null | undefined): string {
  const m = /^#?([0-9a-f]{6})$/i.exec(stored ?? '')
  return m ? '#' + m[1].toUpperCase() : DEFAULT_ACCENT
}

/** Text colour for the user's colour: white, or near-black when that colour is bright. */
export function onAccent(hex: string): string {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex ?? '')
  if (!m) return '#fff'
  const n = parseInt(m[1], 16)
  const f = (v: number) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4 }
  const L = 0.2126 * f(n >> 16) + 0.7152 * f((n >> 8) & 255) + 0.0722 * f(n & 255)
  return L > 0.22 ? '#1B1B25' : '#fff'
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
}

/** Apply the saved density and colour on <html>, and remember the colour for the next load.
 *  The theme and dot-grid preferences the API still stores are not used. */
export function applyTheme({ density, accent }: ThemeOptions): void {
  document.documentElement.setAttribute('data-density', density)
  applyAccent(accent)
  try { localStorage.setItem(ACCENT_STORAGE_KEY, accentOf(accent)) } catch { /* storage blocked */ }
}
