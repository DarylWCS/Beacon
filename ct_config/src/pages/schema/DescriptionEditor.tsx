import { useState } from 'react';
import { Button } from '../../components/common/Button';
import { schemaApi } from '../../api/schema';
import { useSchemaMutation } from '../../hooks/useSchema';
import type { ObjectCatalogue } from '../../types/schema';
import { Card } from './common';

/** The assistant catalogue's description of a table or view and its columns. Saving
 *  marks them verified (the bootstrap script never overwrites them) and puts them on the
 *  object as ClickHouse COMMENTs on the reference server. */
export function DescriptionEditor({ objectId, catalogue }: { objectId: string; catalogue?: ObjectCatalogue }) {
  const [edit, setEdit] = useState(false);
  const [desc, setDesc] = useState(catalogue?.description ?? '');
  const [grain, setGrain] = useState(catalogue?.grain ?? '');
  const [cols, setCols] = useState<Record<string, string>>(
    Object.fromEntries((catalogue?.columns ?? []).map((c) => [c.name, c.description ?? ''])));
  const save = useSchemaMutation(() => schemaApi.putDescription(objectId, {
    description: desc || null, grain: grain || null,
    columns: Object.entries(cols).map(([name, description]) => ({ name, description: description || null })),
  }));

  if (!catalogue?.catalogued) {
    return (
      <Card>
        <div style={{ fontSize: 13, color: 'var(--c-text-muted)' }}>
          Not in the assistant catalogue yet: run <code>scripts/ai_catalog_bootstrap.py</code> once the object exists on the reference server.
        </div>
      </Card>
    );
  }
  const field = { width: '100%', fontSize: 13 };
  return (
    <Card>
      <div className="flex items-center justify-between">
        <div style={{ fontSize: 14, fontWeight: 600 }}>Description {catalogue.verified ? '(verified)' : '(derived, unverified)'}</div>
        {!edit && <Button size="sm" variant="secondary" onClick={() => setEdit(true)}>Edit</Button>}
      </div>
      {!edit ? (
        <div style={{ fontSize: 13, marginTop: 6 }}>
          <div>{catalogue.description || <span style={{ color: 'var(--c-text-muted)' }}>No description.</span>}</div>
          {catalogue.grain && <div style={{ color: 'var(--c-text-muted)' }}>Grain: {catalogue.grain}</div>}
          {catalogue.columns.some((c) => c.description) && (
            <ul style={{ margin: '8px 0 0 18px' }}>
              {catalogue.columns.filter((c) => c.description).map((c) => (
                <li key={c.name}><code>{c.name}</code>: {c.description}</li>
              ))}
            </ul>
          )}
        </div>
      ) : (
        <div style={{ marginTop: 8, display: 'grid', gap: 6 }}>
          <textarea className="border rounded px-2 py-1" style={field} rows={2} placeholder="What one row is, and what it is for"
                    value={desc} onChange={(e) => setDesc(e.target.value)} />
          <input className="border rounded px-2 py-1" style={field} placeholder="Grain (one row per …)"
                 value={grain} onChange={(e) => setGrain(e.target.value)} />
          <div style={{ maxHeight: 360, overflow: 'auto' }}>
            {catalogue.columns.map((c) => (
              <div key={c.name} className="flex items-center gap-2" style={{ marginBottom: 3 }}>
                <code style={{ width: 220, fontSize: 12 }}>{c.name}</code>
                <span style={{ width: 140, fontSize: 11, color: 'var(--c-text-muted)' }}>{c.type}</span>
                <input className="border rounded px-2 py-0.5" style={{ flex: 1, fontSize: 12 }} value={cols[c.name] ?? ''}
                       onChange={(e) => setCols({ ...cols, [c.name]: e.target.value })} />
              </div>
            ))}
          </div>
          <div className="flex items-center gap-2">
            <Button size="sm" loading={save.isPending} onClick={() => save.mutate(undefined, { onSuccess: () => setEdit(false) })}>Save</Button>
            <Button size="sm" variant="ghost" onClick={() => setEdit(false)}>Cancel</Button>
            {save.data && (
              <span style={{ fontSize: 12, color: save.data.comment.error ? '#ca8a04' : '#059669' }}>
                {save.data.comment.error ? `Saved; COMMENT not applied: ${save.data.comment.error}` : `Saved; ${save.data.comment.applied} COMMENT(s) applied`}
              </span>
            )}
            {save.error && <span style={{ fontSize: 12, color: '#dc2626' }}>{String(save.error.message)}</span>}
          </div>
        </div>
      )}
    </Card>
  );
}
