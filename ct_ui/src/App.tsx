import { useEffect, useRef, useState } from 'react'
import { applyTheme, type ThemeName, type Density } from './lib/theme'
import { Button } from './components/ui/Button'
import { IconButton } from './components/ui/IconButton'
import { Pill } from './components/ui/Pill'
import { Popover } from './components/ui/Popover'
import { Drawer } from './components/ui/Drawer'
import { Modal } from './components/ui/Modal'
import { ToastHost } from './components/ui/ToastHost'
import { Icon } from './components/ui/Icon'
import { useToastStore } from './store/toast'

const ACCENT = 'oklch(0.58 0.15 252)'

export default function App() {
  const [theme, setTheme] = useState<ThemeName>('calm')
  const [density, setDensity] = useState<Density>('comfortable')
  const [menuOpen, setMenuOpen] = useState(false)
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [modalOpen, setModalOpen] = useState(false)
  const menuAnchor = useRef<HTMLDivElement>(null)
  const push = useToastStore((s) => s.push)

  useEffect(() => { applyTheme({ theme, accent: ACCENT, density }) }, [theme, density])

  return (
    <div style={{ padding: 32, display: 'flex', flexDirection: 'column', gap: 24, maxWidth: 760, margin: '0 auto' }}>
      <h1 style={{ fontSize: 22, fontWeight: 800, letterSpacing: '-0.02em', margin: 0 }}>ct_ui primitives</h1>

      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
        {(['calm', 'precise', 'soft'] as ThemeName[]).map((t) => (
          <Button key={t} variant={theme === t ? 'primary' : 'outline'} size="sm" onClick={() => setTheme(t)}>{t}</Button>
        ))}
        <Button variant="ghost" size="sm" onClick={() => setDensity((d) => (d === 'compact' ? 'comfortable' : 'compact'))}>
          density: {density}
        </Button>
      </div>

      <section style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
        <Button>Primary</Button>
        <Button variant="outline">Outline</Button>
        <Button variant="ghost">Ghost</Button>
        <IconButton name="settings" label="Settings" />
        <Pill tone="pos">In stock</Pill>
        <Pill tone="warn">Low</Pill>
        <Pill tone="neg">Backorder</Pill>
        <Pill tone="accent">AI</Pill>
      </section>

      <section style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
        <div ref={menuAnchor} style={{ position: 'relative' }}>
          <Button variant="outline" size="sm" onClick={() => setMenuOpen((o) => !o)}>Menu ▾</Button>
          {menuOpen && (
            <Popover onClose={() => setMenuOpen(false)} triggerRef={menuAnchor} className="menu-pop">
              <button onClick={() => { push('Refreshed'); setMenuOpen(false) }}><Icon name="refresh" size={15} /> Refresh</button>
              <button onClick={() => setMenuOpen(false)}><Icon name="duplicate" size={15} /> Duplicate</button>
              <button className="danger" onClick={() => setMenuOpen(false)}><Icon name="trash" size={15} /> Remove</button>
            </Popover>
          )}
        </div>
        <Button variant="outline" size="sm" onClick={() => setDrawerOpen(true)}>Open drawer</Button>
        <Button variant="outline" size="sm" onClick={() => setModalOpen(true)}>Open modal</Button>
        <Button variant="ghost" size="sm" onClick={() => push('Saved successfully', 'ok')}>Toast ok</Button>
        <Button variant="ghost" size="sm" onClick={() => push('Fill required fields', 'warn')}>Toast warn</Button>
      </section>

      <Drawer open={drawerOpen} onClose={() => setDrawerOpen(false)} title="Alert detail"
        footer={<Button onClick={() => setDrawerOpen(false)}>Acknowledge</Button>}>
        <p style={{ fontSize: 13.5, lineHeight: 1.6, color: 'var(--text-soft)' }}>
          A right-side drawer with a focus trap, scrim, and slide-in animation.
        </p>
      </Drawer>

      <Modal open={modalOpen} onClose={() => setModalOpen(false)} title="On-time delivery" subtitle="Last 14 days">
        <div style={{ height: 200, display: 'grid', placeItems: 'center', color: 'var(--text-faint)' }}>
          Fullscreen card body goes here (Plan 3).
        </div>
      </Modal>

      <ToastHost />
    </div>
  )
}
