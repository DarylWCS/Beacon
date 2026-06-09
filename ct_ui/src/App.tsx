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
import { CardShell } from './components/cards/CardShell'
import type { Card } from './types/card'

const ACCENT = 'oklch(0.58 0.15 252)'

const DEMO_CARDS: Card[] = [
  { id: 'k1', key: 'otd', type: 'kpi', title: 'On-time delivery', subtitle: 'last 14d', span: 1, position: 0,
    data: { value: '94.2', unit: '%', delta: 1.8, deltaLabel: 'vs last wk', spark: [90, 91, 89, 93, 95, 94, 96], good: 'up', foot: '12,840 shipments' } },
  { id: 'd1', key: 'carriermix', type: 'donut', title: 'Carrier mix', subtitle: 'Outbound volume', span: 1, position: 1,
    data: { segments: [{ name: 'Regional', value: 42 }, { name: 'National', value: 31 }, { name: 'LTL freight', value: 18 }, { name: 'Parcel', value: 9 }] } },
  { id: 'l1', key: 'revtrend', type: 'line', title: 'Revenue trend', subtitle: 'Last 12 months · USD', span: 2, position: 2,
    data: { labels: ['Jan','Feb','Mar','Apr','May','Jun'], series: [{ name: 'Actual', values: [280, 300, 320, 360, 400, 440], accent: true }, { name: 'Plan', values: [300, 312, 324, 336, 348, 360], dashed: true }], yfmt: 'usdK' } },
  { id: 'b1', key: 'invregion', type: 'bar', title: 'Inventory by region', subtitle: 'On-hand units · thousands', span: 2, position: 3,
    data: { labels: ['West','Midwest','South','NE','Intl'], values: [428, 386, 512, 274, 198], yfmt: 'plainK' } },
]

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

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, minmax(0,1fr))', gap: 18, alignItems: 'stretch' }}>
        {DEMO_CARDS.map((c) => (
          <CardShell key={c.id} card={c} aiBadge={c.id === 'k1'}
            onExpand={() => push('Fullscreen (Plan 4)', 'neutral')}
            onDuplicate={() => push('Duplicated (Plan 4)', 'ok')}
            onRemove={() => push('Removed (Plan 4)', 'neutral')} />
        ))}
      </div>

      <ToastHost />
    </div>
  )
}
