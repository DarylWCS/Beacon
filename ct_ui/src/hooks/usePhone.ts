import { useMediaQuery } from './useMediaQuery'

/** The width at which the menu stacks on top (shell.css, board.css use the same). */
export function usePhone(): boolean {
  return useMediaQuery('(max-width: 720px)')
}
