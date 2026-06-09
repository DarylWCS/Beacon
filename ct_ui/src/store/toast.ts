import { create } from 'zustand'

export type ToastKind = 'ok' | 'warn' | 'neutral'
export interface Toast { id: number; msg: string; kind: ToastKind }

interface ToastState {
  toasts: Toast[]
  push: (msg: string, kind?: ToastKind) => void
  dismiss: (id: number) => void
}

let _id = 0

export const useToastStore = create<ToastState>((set) => ({
  toasts: [],
  push: (msg, kind = 'ok') => {
    const id = ++_id
    set((s) => ({ toasts: [...s.toasts, { id, msg, kind }] }))
    setTimeout(() => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })), 2600)
  },
  dismiss: (id) => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),
}))
