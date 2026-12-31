import { useCallback, useSyncExternalStore } from 'react'

const mql = (query: string) => (typeof window.matchMedia === 'function' ? window.matchMedia(query) : null)

/** Whether a CSS media query matches, kept up to date. False where there is no layout. */
export function useMediaQuery(query: string): boolean {
  const subscribe = useCallback((onChange: () => void) => {
    const m = mql(query)
    m?.addEventListener('change', onChange)
    return () => m?.removeEventListener('change', onChange)
  }, [query])
  return useSyncExternalStore(subscribe, () => mql(query)?.matches ?? false)
}
