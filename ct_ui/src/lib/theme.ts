export type Density = 'comfortable' | 'compact'

export interface ThemeOptions {
  density: Density
}

/** Apply the density on <html>. Beacon has one theme and a fixed accent (tokens.css); the
 *  theme, accent and dot-grid preferences the API still stores are no longer applied, so
 *  anything an older build set on <html> is cleared here. */
export function applyTheme({ density }: ThemeOptions): void {
  const root = document.documentElement
  root.removeAttribute('data-theme')
  for (const v of ['--accent', '--accent-strong', '--accent-soft', '--accent-softer', '--accent-ring']) {
    root.style.removeProperty(v)
  }
  root.setAttribute('data-density', density)
}
