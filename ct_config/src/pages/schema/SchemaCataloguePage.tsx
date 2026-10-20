import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { Badge } from '../../components/common/Badge';
import { LoadingSpinner } from '../../components/common/LoadingSpinner';
import { schemaApi } from '../../api/schema';
import { useSchemaMutation } from '../../hooks/useSchema';
import type { CatalogDomains, GlossaryTerm } from '../../types/schema';
import { Card, SchemaTabs, WhoBar, when } from './common';

const input = 'border rounded px-2 py-1 text-sm';
const list = (s: string) => s.split(',').map((x) => x.trim()).filter(Boolean);

function TermRow({ t, onSaved }: { t: GlossaryTerm; onSaved: () => void }) {
  const [edit, setEdit] = useState(false);
  const [v, setV] = useState({ ...t, see: t.see_also.join(', '), al: t.aliases.join(', ') });
  const save = useSchemaMutation(() => schemaApi.putTerm(t.term, {
    expansion: v.expansion, definition: v.definition, see_also: list(v.see), aliases: list(v.al), verified: v.verified,
  }));
  const del = useSchemaMutation(() => schemaApi.deleteTerm(t.term));
  if (!edit) {
    return (
      <tr style={{ borderBottom: '1px solid var(--c-border-light)', verticalAlign: 'top' }}>
        <td style={{ padding: '8px 12px 8px 0', fontWeight: 600 }}>{t.term}</td>
        <td style={{ padding: '8px 12px 8px 0' }}>
          {t.expansion && <div style={{ fontStyle: 'italic' }}>{t.expansion}</div>}
          <div>{t.definition}</div>
          {t.aliases.length > 0 && <div style={{ fontSize: 12, color: 'var(--c-text-muted)' }}>also: {t.aliases.join(', ')}</div>}
        </td>
        <td style={{ padding: '8px 12px 8px 0' }}>{t.verified ? <Badge variant="success">verified</Badge> : <Badge variant="warning">unverified</Badge>}</td>
        <td style={{ padding: '8px 0', whiteSpace: 'nowrap' }}>
          <button className="text-xs" style={{ color: 'var(--c-accent)' }} onClick={() => setEdit(true)}>Edit</button>
        </td>
      </tr>
    );
  }
  return (
    <tr style={{ background: 'var(--c-bg-subtle)' }}>
      <td style={{ padding: 8, fontWeight: 600, verticalAlign: 'top' }}>{t.term}</td>
      <td style={{ padding: 8 }} colSpan={2}>
        <input className={input} style={{ width: '100%', marginBottom: 6 }} placeholder="Expansion"
               value={v.expansion ?? ''} onChange={(e) => setV({ ...v, expansion: e.target.value })} />
        <textarea className={input} style={{ width: '100%' }} rows={3} value={v.definition}
                  onChange={(e) => setV({ ...v, definition: e.target.value })} />
        <div className="flex gap-2" style={{ marginTop: 6 }}>
          <input className={input} style={{ flex: 1 }} placeholder="Also called (comma separated)" value={v.al}
                 onChange={(e) => setV({ ...v, al: e.target.value })} />
          <input className={input} style={{ flex: 1 }} placeholder="See also (terms)" value={v.see}
                 onChange={(e) => setV({ ...v, see: e.target.value })} />
          <label className="text-sm"><input type="checkbox" checked={v.verified} onChange={(e) => setV({ ...v, verified: e.target.checked })} /> verified</label>
        </div>
      </td>
      <td style={{ padding: 8, verticalAlign: 'top', whiteSpace: 'nowrap' }}>
        <Button size="sm" loading={save.isPending} onClick={() => save.mutate(undefined, { onSuccess: () => { setEdit(false); onSaved(); } })}>Save</Button>{' '}
        <Button size="sm" variant="ghost" onClick={() => setEdit(false)}>Cancel</Button>{' '}
        <Button size="sm" variant="ghost" onClick={() => { if (confirm(`Delete ${t.term}?`)) del.mutate(undefined, { onSuccess: onSaved }); }}>Delete</Button>
        {save.error && <div style={{ color: '#dc2626', fontSize: 12 }}>{String(save.error.message)}</div>}
      </td>
    </tr>
  );
}

function Glossary() {
  const q = useQuery({ queryKey: ['schema', 'glossary'], queryFn: schemaApi.glossary });
  const [search, setSearch] = useState('');
  const [newTerm, setNewTerm] = useState('');
  const add = useSchemaMutation((term: string) => schemaApi.putTerm(term, {
    expansion: null, definition: '', see_also: [], aliases: [], verified: false,
  }));
  if (q.isLoading) return <LoadingSpinner />;
  const terms = (q.data ?? []).filter((t) => !search || `${t.term} ${t.expansion ?? ''} ${t.definition} ${t.aliases.join(' ')}`
    .toLowerCase().includes(search.toLowerCase()));
  return (
    <Card>
      <div className="flex flex-wrap items-center gap-2 text-sm" style={{ marginBottom: 10 }}>
        <input className={input} placeholder="Search terms" value={search} onChange={(e) => setSearch(e.target.value)} />
        <span style={{ color: 'var(--c-text-muted)' }}>{terms.length} of {q.data?.length ?? 0}; unverified terms reach the assistant with a caveat</span>
        <span style={{ flex: 1 }} />
        <input className={input} placeholder="New term" value={newTerm} onChange={(e) => setNewTerm(e.target.value)} />
        <Button size="sm" variant="secondary" disabled={!newTerm.trim()} onClick={() => add.mutate(newTerm.trim(), { onSuccess: () => setNewTerm('') })}>Add</Button>
      </div>
      <table style={{ width: '100%', fontSize: 13, borderCollapse: 'collapse' }}>
        <tbody>{terms.map((t) => <TermRow key={`${t.term}-${t.updated_at}`} t={t} onSaved={() => q.refetch()} />)}</tbody>
      </table>
    </Card>
  );
}

function Domains() {
  const q = useQuery({ queryKey: ['schema', 'domains'], queryFn: schemaApi.domains });
  const [d, setD] = useState<CatalogDomains | null>(null);
  const [hidden, setHidden] = useState('');
  useEffect(() => { if (q.data) { setD(q.data); setHidden(q.data.hidden.join('\n')); } }, [q.data]);
  const save = useSchemaMutation((body: CatalogDomains) => schemaApi.putDomains(body));
  if (q.isLoading || !d) return <LoadingSpinner />;
  const names = d.domains.map((x) => x.name);
  const move = (i: number, by: number) => {
    const p = [...d.patterns];
    const j = i + by;
    if (j < 0 || j >= p.length) return;
    [p[i], p[j]] = [p[j], p[i]];
    setD({ ...d, patterns: p });
  };
  return (
    <div style={{ display: 'grid', gap: 16 }}>
      <Card>
        <div style={{ fontSize: 14, fontWeight: 600, marginBottom: 8 }}>Domains</div>
        <table style={{ width: '100%', fontSize: 13 }}>
          <tbody>
            {d.domains.map((x, i) => (
              <tr key={x.name}>
                <td style={{ padding: '4px 12px 4px 0', fontWeight: 600, width: 140 }}>{x.name}</td>
                <td style={{ padding: '4px 12px 4px 0' }}>
                  <input className={input} style={{ width: '100%' }} placeholder="What belongs here" value={x.description ?? ''}
                         onChange={(e) => setD({ ...d, domains: d.domains.map((y, j) => j === i ? { ...y, description: e.target.value } : y) })} />
                </td>
                <td style={{ whiteSpace: 'nowrap' }}>
                  <label className="text-xs"><input type="checkbox" checked={x.verified}
                    onChange={(e) => setD({ ...d, domains: d.domains.map((y, j) => j === i ? { ...y, verified: e.target.checked } : y) })} /> verified</label>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <Button size="sm" variant="ghost" onClick={() => {
          const name = prompt('New domain name')?.trim();
          if (name) setD({ ...d, domains: [...d.domains, { name, description: '', verified: false }] });
        }}>Add domain</Button>
      </Card>
      <Card>
        <div style={{ fontSize: 14, fontWeight: 600 }}>Table-name patterns</div>
        <div style={{ fontSize: 12, color: 'var(--c-text-muted)', marginBottom: 8 }}>
          Checked top to bottom against each table name; the first match decides the domain (`*` matches anything).
        </div>
        {d.patterns.map((p, i) => (
          <div key={i} className="flex items-center gap-2" style={{ marginBottom: 4 }}>
            <span style={{ width: 28, color: 'var(--c-text-muted)', fontSize: 12 }}>{i + 1}</span>
            <input className={`${input} font-mono`} value={p.pattern}
                   onChange={(e) => setD({ ...d, patterns: d.patterns.map((x, j) => j === i ? { ...x, pattern: e.target.value } : x) })} />
            <select className={input} value={p.domain}
                    onChange={(e) => setD({ ...d, patterns: d.patterns.map((x, j) => j === i ? { ...x, domain: e.target.value } : x) })}>
              {names.map((n) => <option key={n} value={n}>{n}</option>)}
            </select>
            <button className="text-xs" onClick={() => move(i, -1)}>↑</button>
            <button className="text-xs" onClick={() => move(i, 1)}>↓</button>
            <button className="text-xs" style={{ color: '#dc2626' }} onClick={() => setD({ ...d, patterns: d.patterns.filter((_, j) => j !== i) })}>remove</button>
          </div>
        ))}
        <Button size="sm" variant="ghost" onClick={() => setD({ ...d, patterns: [...d.patterns, { pattern: '', domain: names[0] ?? '' }] })}>Add pattern</Button>
      </Card>
      <Card>
        <div style={{ fontSize: 14, fontWeight: 600 }}>Hidden from the assistant</div>
        <div style={{ fontSize: 12, color: 'var(--c-text-muted)', marginBottom: 6 }}>One pattern per line: legacy or duplicate tables the assistant should never see.</div>
        <textarea className={`${input} font-mono`} style={{ width: '100%' }} rows={6} value={hidden} onChange={(e) => setHidden(e.target.value)} />
      </Card>
      <div className="flex items-center gap-2">
        <Button loading={save.isPending}
                onClick={() => save.mutate({ ...d, patterns: d.patterns.filter((p) => p.pattern.trim()), hidden: hidden.split('\n').map((x) => x.trim()).filter(Boolean) })}>
          Save domains
        </Button>
        <span style={{ fontSize: 12, color: 'var(--c-text-muted)' }}>Tables get their domain the next time scripts/ai_catalog_bootstrap.py runs.</span>
        {save.isSuccess && <span style={{ fontSize: 12, color: '#059669' }}>Saved {when(new Date().toISOString())}</span>}
        {save.error && <span style={{ fontSize: 12, color: '#dc2626' }}>{String(save.error.message)}</span>}
      </div>
    </div>
  );
}

export function SchemaCataloguePage() {
  const [tab, setTab] = useState<'glossary' | 'domains'>('glossary');
  return (
    <div className="p-6">
      <PageHeader
        title="Schema"
        description="The words and groupings the Beacon assistant reads. Table and column descriptions are edited on each object's page."
        actions={<>
          <a href={schemaApi.exportUrl('markdown')} className="text-sm" style={{ color: 'var(--c-accent)' }}>Export (Markdown)</a>
          <a href={schemaApi.exportUrl('json')} className="text-sm" style={{ color: 'var(--c-accent)' }}>JSON</a>
        </>}
      />
      <SchemaTabs />
      <WhoBar />
      <div className="flex gap-2" style={{ marginBottom: 12 }}>
        <Button size="sm" variant={tab === 'glossary' ? 'primary' : 'secondary'} onClick={() => setTab('glossary')}>Glossary</Button>
        <Button size="sm" variant={tab === 'domains' ? 'primary' : 'secondary'} onClick={() => setTab('domains')}>Domains</Button>
      </div>
      {tab === 'glossary' ? <Glossary /> : <Domains />}
    </div>
  );
}
