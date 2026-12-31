import { useState, type CSSProperties } from 'react'
import { Icon } from '../ui/Icon'
import { useToastStore } from '../../store/toast'
import type { FormData } from '../../types/card'

const inputStyle: CSSProperties = {
  width: '100%', border: '1px solid var(--border-strong)', borderRadius: 999, minHeight: 44,
  padding: '8px 16px', fontSize: 14, fontFamily: 'inherit', color: 'var(--text)',
  background: 'var(--surface)',
}

export function FormCard({ data }: { data: FormData }) {
  const push = useToastStore((s) => s.push)
  const [vals, setVals] = useState<Record<string, string>>({})
  const [done, setDone] = useState(false)
  const set = (k: string, v: string) => setVals((s) => ({ ...s, [k]: v }))

  const submit = () => {
    const missing = data.fields.filter((f) => f.req && !vals[f.k])
    if (missing.length) { push('Fill required fields', 'warn'); return }
    setDone(true)
    push('Saved successfully', 'ok')
  }

  if (done) {
    return (
      <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', gap: 12, padding: '20px 0', textAlign: 'center', minHeight: 160 }}>
        <div style={{ width: 46, height: 46, borderRadius: 999, background: 'var(--pos-soft)', color: 'var(--pos)', display: 'grid', placeItems: 'center' }}>
          <Icon name="check" size={24} stroke={2.4} />
        </div>
        <div style={{ fontWeight: 600 }}>Saved successfully</div>
        <div style={{ fontSize: 13, color: 'var(--text-soft)', maxWidth: 240 }}>The record was written to the operational system and will sync to connected views.</div>
        <button onClick={() => { setDone(false); setVals({}) }} className="btn-ghost" style={{ marginTop: 4 }}>Add another</button>
      </div>
    )
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 11 }}>
      {data.fields.map((f) => (
        <div key={f.k} style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
          <label style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-soft)', display: 'flex', gap: 4 }}>
            {f.label}{f.req && <span style={{ color: 'var(--neg)' }}>*</span>}
          </label>
          {f.type === 'textarea' ? (
            <textarea rows={2} placeholder={f.placeholder} value={vals[f.k] || ''} onChange={(e) => set(f.k, e.target.value)} style={{ ...inputStyle, resize: 'vertical', borderRadius: 'var(--radius-tile)' }} />
          ) : f.type === 'select' ? (
            <select value={vals[f.k] || ''} onChange={(e) => set(f.k, e.target.value)} style={{ ...inputStyle, appearance: 'none', cursor: 'pointer' }}>
              <option value="" disabled>Select…</option>
              {f.options?.map((o) => <option key={o} value={o}>{o}</option>)}
            </select>
          ) : f.type === 'segment' ? (
            <div style={{ display: 'flex', gap: 5, flexWrap: 'wrap' }}>
              {f.options?.map((o) => (
                <button key={o} type="button" onClick={() => set(f.k, o)} style={{
                  minHeight: 44, padding: '0 16px', borderRadius: 999, fontSize: 14, fontWeight: 600,
                  border: '1px solid ' + (vals[f.k] === o ? 'var(--accent)' : 'var(--border-strong)'),
                  background: vals[f.k] === o ? 'var(--accent-soft)' : 'var(--surface)',
                  color: vals[f.k] === o ? 'var(--accent-strong)' : 'var(--text-soft)',
                }}>{o}</button>
              ))}
            </div>
          ) : (
            <input type={f.type === 'number' ? 'number' : f.type === 'date' ? 'date' : 'text'} placeholder={f.placeholder}
              value={vals[f.k] || ''} onChange={(e) => set(f.k, e.target.value)} style={inputStyle} />
          )}
        </div>
      ))}
      <button type="button" onClick={submit} className="btn-primary" style={{ marginTop: 4, width: '100%', justifyContent: 'center' }}>
        {data.submitLabel}
      </button>
    </div>
  )
}
