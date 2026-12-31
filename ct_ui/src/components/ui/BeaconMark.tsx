/** The Beacon icon: a white lighthouse with signal rings on a dark shade of the user's
 *  colour. public/favicon.svg is the same drawing in the default colour; change both.
 *  `decorative` hides it from screen readers where the name is already beside it. */
export function BeaconMark({ size = 28, decorative = false }: { size?: number; decorative?: boolean }) {
  const a11y = decorative ? { 'aria-hidden': true } : { role: 'img', 'aria-label': 'Beacon' }
  return (
    <svg viewBox="0 0 64 64" width={size} height={size} className="beacon-mark" {...a11y}>
      <rect x="1" y="1" width="62" height="62" rx="17"
        style={{ fill: 'color-mix(in srgb, var(--accent) 55%, #0A0A12)' }} />
      <path d="M21 10a15 15 0 000 20M43 10a15 15 0 010 20M15 5a23 23 0 000 30M49 5a23 23 0 010 30"
        style={{ fill: 'none', stroke: 'color-mix(in srgb, var(--accent) 55%, #fff)', strokeWidth: 3, strokeLinecap: 'round' }} />
      <path d="M25.5 16L32 9l6.5 7zM27 16h10v8H27zM24 24h16v3H24zM27 27h10l4 27H23zM19 54h26v3.5H19z" fill="#fff" />
      <circle cx="32" cy="20" r="2.4" style={{ fill: 'color-mix(in srgb, var(--accent) 55%, #fff)' }} />
    </svg>
  )
}
