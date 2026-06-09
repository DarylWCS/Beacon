import { useState, type RefObject } from 'react'
import { Popover } from '../ui/Popover'
import { Icon, type IconName } from '../ui/Icon'
import type { LibraryGroup } from '../../types/board'

export function AddCardMenu({ library, onAdd, onClose, triggerRef }: {
  library: LibraryGroup[]
  onAdd: (key: string) => void
  onClose: () => void
  triggerRef?: RefObject<HTMLElement | null>
}) {
  const [q, setQ] = useState('')
  const ql = q.toLowerCase()
  return (
    <Popover onClose={onClose} triggerRef={triggerRef} role="dialog" className="lib-pop">
      <div style={{ padding: '12px 12px 8px' }}>
        <div style={{ fontSize: 13.5, fontWeight: 700, marginBottom: 2 }}>Add a card</div>
        <div style={{ fontSize: 11.5, color: 'var(--text-faint)', marginBottom: 10 }}>Pick from the library — or just ask the assistant.</div>
        <div className="lib-search">
          <Icon name="search" size={14} style={{ color: 'var(--text-faint)' }} />
          <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search cards…" />
        </div>
      </div>
      <div className="lib-list scroll">
        {library.map((group) => {
          const items = group.items.filter((it) => !ql || it.label.toLowerCase().includes(ql) || it.desc.toLowerCase().includes(ql))
          if (!items.length) return null
          return (
            <div key={group.group} style={{ marginBottom: 8 }}>
              <div className="eyebrow" style={{ fontSize: 10, color: 'var(--text-faint)', padding: '4px 12px' }}>{group.group}</div>
              {items.map((it) => (
                <button key={it.key} type="button" className="lib-item" onClick={() => { onAdd(it.key); onClose() }}>
                  <span style={{ width: 30, height: 30, borderRadius: 8, background: 'var(--gray-100)', color: 'var(--text-soft)', display: 'grid', placeItems: 'center', flex: 'none' }}>
                    <Icon name={it.icon as IconName} size={15} />
                  </span>
                  <div style={{ minWidth: 0, textAlign: 'left', flex: 1 }}>
                    <div style={{ fontSize: 13, fontWeight: 500 }}>{it.label}</div>
                    <div style={{ fontSize: 11, color: 'var(--text-faint)' }}>{it.desc}</div>
                  </div>
                  <Icon name="plus" size={15} style={{ color: 'var(--text-faint)', flex: 'none' }} />
                </button>
              ))}
            </div>
          )
        })}
      </div>
    </Popover>
  )
}
