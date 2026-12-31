import { describe, it, expect, vi, afterEach } from 'vitest'
import { act, renderHook } from '@testing-library/react'
import { usePanels } from './usePanels'
import type { Prefs } from '../types/board'

const PREFS: Prefs = { theme: 'calm', accent: '#5B5BD6', density: 'comfortable', chat_side: 'right', rail_open: true, chat_open: true, dotgrid: false }
const phone = (matches: boolean) => vi.stubGlobal('matchMedia', () => ({ matches, addEventListener: vi.fn(), removeEventListener: vi.fn() }))
afterEach(() => vi.unstubAllGlobals())

describe('usePanels', () => {
  it('uses and saves the preference on a wide screen', () => {
    phone(false)
    const save = vi.fn()
    const { result } = renderHook(() => usePanels(PREFS, save))
    expect(result.current.prefs).toEqual(PREFS)
    act(() => result.current.setPref({ chat_open: false }))
    expect(save).toHaveBeenCalledWith({ chat_open: false })
  })
  it('starts closed on a phone and never saves a panel there', () => {
    phone(true)
    const save = vi.fn()
    const { result } = renderHook(() => usePanels(PREFS, save))
    expect(result.current.prefs).toMatchObject({ rail_open: false, chat_open: false })
    act(() => result.current.setPref({ chat_open: true }))
    expect(result.current.prefs).toMatchObject({ rail_open: false, chat_open: true })
    expect(save).not.toHaveBeenCalled()
    act(() => result.current.setPref({ accent: '#2B7FFF' }))
    expect(save).toHaveBeenCalledWith({ accent: '#2B7FFF' })
  })
})
