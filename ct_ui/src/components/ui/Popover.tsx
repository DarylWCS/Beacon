import { useEffect, useRef, type ReactNode, type RefObject } from 'react'

export function Popover({ onClose, triggerRef, className = '', role = 'menu', children }: {
  onClose: () => void
  /** The element that toggles the popover. Mousedowns on it are ignored so the
   *  trigger's own click handler can close it, instead of this closing it and
   *  the trigger immediately re-opening it. */
  triggerRef?: RefObject<HTMLElement | null>
  className?: string
  role?: string
  children: ReactNode
}) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const onDown = (e: MouseEvent) => {
      const target = e.target as Node
      if (ref.current?.contains(target)) return
      if (triggerRef?.current?.contains(target)) return
      onClose()
    }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    // capture phase so it runs before React's bubbling handlers
    document.addEventListener('mousedown', onDown, true)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown, true)
      document.removeEventListener('keydown', onKey)
    }
  }, [onClose, triggerRef])

  return (
    <div ref={ref} role={role} className={className} style={{ animation: 'pop-in .14s ease' }}>
      {children}
    </div>
  )
}
