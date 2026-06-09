export type ThemeName = 'calm' | 'precise' | 'soft'
export type Density = 'comfortable' | 'compact'

export interface ThemeOptions {
  theme: ThemeName
  accent: string // an oklch(L C H) string; the 5 presets live in the Tweaks panel (Plan 4)
  density: Density
}

const r4 = (n: number) => Math.round(n * 10000) / 10000

/** Apply theme + density attributes on <html> and derive the --accent-* family. */
export function applyTheme({ theme, accent, density }: ThemeOptions): void {
  const root = document.documentElement
  root.setAttribute('data-theme', theme)
  root.setAttribute('data-density', density)
  root.style.setProperty('--accent', accent)

  const m = /oklch\(([\d.]+) ([\d.]+) ([\d.]+)/.exec(accent)
  if (!m) return
  const L = parseFloat(m[1])
  const C = parseFloat(m[2])
  const H = m[3]
  root.style.setProperty('--accent-strong', `oklch(${r4(Math.max(0.4, L - 0.08))} ${C} ${H})`)
  root.style.setProperty('--accent-soft', `oklch(0.95 ${r4(Math.min(0.04, C * 0.2))} ${H})`)
  root.style.setProperty('--accent-softer', `oklch(0.975 ${r4(Math.min(0.02, C * 0.12))} ${H})`)
  root.style.setProperty('--accent-ring', `oklch(${L} ${C} ${H} / 0.3)`)
}
