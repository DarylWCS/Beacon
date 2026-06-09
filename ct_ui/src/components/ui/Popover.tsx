import { useEffect, useRef, type ReactNode } from 'react'

export function Popover({ onClose, className = '', role = 'menu', children }: {
  onClose: () => void
  className?: string
  role?: string
  children: ReactNode
}) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const onDown = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) onClose()
    }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    // capture phase so it runs before React's bubbling handlers
    document.addEventListener('mousedown', onDown, true)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown, true)
      document.removeEventListener('keydown', onKey)
    }
  }, [onClose])

  return (
    <div ref={ref} role={role} className={className} style={{ animation: 'pop-in .14s ease' }}>
      {children}
    </div>
  )
}
