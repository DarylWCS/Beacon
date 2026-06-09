import { describe, it, expect, beforeEach, vi, afterEach } from 'vitest'
import { useToastStore } from './toast'

describe('toast store', () => {
  beforeEach(() => { useToastStore.setState({ toasts: [] }); vi.useFakeTimers() })
  afterEach(() => { vi.useRealTimers() })

  it('push adds a toast with an id and default kind', () => {
    useToastStore.getState().push('Saved')
    const toasts = useToastStore.getState().toasts
    expect(toasts).toHaveLength(1)
    expect(toasts[0]).toMatchObject({ msg: 'Saved', kind: 'ok' })
    expect(typeof toasts[0].id).toBe('number')
  })
  it('auto-dismisses after 2600ms', () => {
    useToastStore.getState().push('Bye', 'warn')
    expect(useToastStore.getState().toasts).toHaveLength(1)
    vi.advanceTimersByTime(2600)
    expect(useToastStore.getState().toasts).toHaveLength(0)
  })
  it('dismiss removes a specific toast', () => {
    useToastStore.getState().push('a')
    const id = useToastStore.getState().toasts[0].id
    useToastStore.getState().dismiss(id)
    expect(useToastStore.getState().toasts).toHaveLength(0)
  })
})
