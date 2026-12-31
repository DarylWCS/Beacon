import { useQuery } from '@tanstack/react-query'
import { insightApi } from '../../api/insight'
import { SqlDisclosure } from '../chat/SqlDisclosure'
import { Drawer } from '../ui/Drawer'
import { useState } from 'react'
import type { InsightPlan, InsightResult, InsightStepResult } from '../../types/card'

/**
 * The data behind one finding: each step it cites, with the cited rows highlighted, and
 * the SQL or metric binding that produced it. Read from the run that wrote the answer,
 * so it shows what the analyst saw, not what the data says now.
 */
export function InsightEvidenceDrawer({ cardId, result, finding, onClose }: {
  cardId: string
  result: InsightResult
  /** One finding's data, or every finding's. */
  finding: number | 'all'
  onClose: () => void
}) {
  const runQ = useQuery({
    queryKey: ['insight-run', cardId, result.run_id],
    queryFn: () => insightApi.runDetail(cardId, result.run_id as string),
    enabled: !!result.run_id,
    staleTime: Infinity,
  })
  const f = finding === 'all' ? null : result.findings[finding]
  const evidence = f ? f.evidence : result.findings.flatMap((x) => x.evidence)
  // two findings can cite the same step
  const cited = new Map<string, number[]>()
  for (const e of evidence) cited.set(e.step, [...(cited.get(e.step) ?? []), ...(e.rows ?? [])])
  const steps = (runQ.data?.step_results ?? []).filter((s) => cited.has(s.id))

  return (
    <Drawer open onClose={onClose} title="Evidence">
      {f && <p style={{ margin: '0 0 12px', fontSize: 13, lineHeight: 1.45 }}>{f.text}</p>}
      {!result.run_id && <Muted>This answer has no run to show.</Muted>}
      {runQ.isLoading && <Muted>Loading…</Muted>}
      {runQ.isError && <Muted>Could not load the run.</Muted>}
      {runQ.data && steps.length === 0 && <Muted>{f ? 'The finding cites' : 'The findings cite'} no step.</Muted>}
      {steps.map((s) => <StepTable key={s.id} step={s} rows={cited.get(s.id) ?? []} />)}
    </Drawer>
  )
}

export function StepTable({ step, rows }: { step: InsightStepResult; rows: number[] }) {
  const highlight = new Set(rows)
  return (
    <section style={{ marginBottom: 18 }}>
      <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 2 }}>{step.purpose}</div>
      <div style={{ fontSize: 11, color: 'var(--text-faint)', marginBottom: 6 }} className="tnum">
        {step.id} · {step.row_count} row{step.row_count === 1 ? '' : 's'} · {step.ms} ms
      </div>
      {step.error ? <Muted>{step.error}</Muted> : (
        <div className="scroll" style={{ overflowX: 'auto' }}>
          <table className="insight-table tnum">
            <thead><tr><th>#</th>{step.columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
            <tbody>
              {step.rows.map((r, i) => (
                <tr key={i} className={highlight.has(i) ? 'is-cited' : ''} data-cited={highlight.has(i) || undefined}>
                  <td>{i}</td>{step.columns.map((c) => <td key={c}>{r[c] === '' ? '–' : r[c]}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {step.sql
        ? <SqlDisclosure items={[{ sql: step.sql, rows: step.row_count, ms: step.ms }]} />
        : step.binding && <pre className="mono" style={{ fontSize: 11, whiteSpace: 'pre-wrap' }}>
            {JSON.stringify(step.binding, null, 2)}</pre>}
    </section>
  )
}

/** The saved plan, for Show plan in the card menu. */
export function InsightPlanDrawer({ plan, error, onReplan, onClose }: {
  plan: InsightPlan | null | undefined
  error?: string | null
  onReplan: () => void
  onClose: () => void
}) {
  return (
    <Drawer open onClose={onClose} title="Plan"
      footer={<button type="button" className="insight-link" onClick={() => { onReplan(); onClose() }}>Re-plan</button>}>
      {error && <p className="insight-error" style={{ marginTop: 0 }}>{error}</p>}
      {!plan ? <Muted>No plan yet.</Muted> : (
        <>
          <div style={{ fontSize: 11, color: 'var(--text-faint)', marginBottom: 10 }} className="tnum">
            Version {plan.version} · {plan.steps.length} step{plan.steps.length === 1 ? '' : 's'}
          </div>
          {plan.notes && <p style={{ fontSize: 13, color: 'var(--text-soft)', marginTop: 0 }}>{plan.notes}</p>}
          {plan.steps.map((s) => (
            <section key={s.id} style={{ marginBottom: 14 }}>
              <div style={{ fontSize: 13, fontWeight: 600 }}>{s.purpose}</div>
              <div style={{ fontSize: 11, color: 'var(--text-faint)' }}>{s.id} · {s.kind}</div>
              {s.kind === 'sql'
                ? <SqlDisclosure items={[{ sql: s.sql, rows: null, ms: null }]} />
                : <pre className="mono" style={{ fontSize: 11, whiteSpace: 'pre-wrap', margin: '4px 0 0' }}>
                    {JSON.stringify({ metric: s.metric_id, window: s.window, bucket: s.bucket,
                      group_by: s.group_by, filters: s.filters, target: s.target }, null, 2)}</pre>}
            </section>
          ))}
        </>
      )}
    </Drawer>
  )
}

function Muted({ children }: { children: React.ReactNode }) {
  return <p style={{ fontSize: 13, color: 'var(--text-faint)', margin: '6px 0' }}>{children}</p>
}

/** Run history: the card's recent runs, newest first; a run opens its step results. */
export function InsightRunsDrawer({ cardId, onClose }: { cardId: string; onClose: () => void }) {
  const runsQ = useQuery({ queryKey: ['insight-runs', cardId], queryFn: () => insightApi.runs(cardId, 30) })
  const [open, setOpen] = useState<string | null>(null)
  const detailQ = useQuery({
    queryKey: ['insight-run', cardId, open],
    queryFn: () => insightApi.runDetail(cardId, open as string),
    enabled: !!open,
    staleTime: Infinity,
  })
  return (
    <Drawer open onClose={onClose} title="Run history">
      {runsQ.isLoading && <Muted>Loading…</Muted>}
      {runsQ.isError && <Muted>Could not load the runs.</Muted>}
      {runsQ.data?.length === 0 && <Muted>No runs yet.</Muted>}
      {(runsQ.data ?? []).map((r) => (
        <section key={r.id} style={{ borderBottom: '1px solid var(--border)', padding: '8px 0' }}>
          <button type="button" className="insight-finding" onClick={() => setOpen(open === r.id ? null : r.id)}>
            <span className="tnum" style={{ fontSize: 11, color: 'var(--text-faint)' }}>
              {new Date(r.started_at).toLocaleString([], { dateStyle: 'short', timeStyle: 'short' })}
              {' · '}{r.kind === 'plan' ? 'Plan' : 'Answer'}{' · '}{r.status}
              {r.usage ? ` · ${(Number(r.usage.input_tokens ?? 0) + Number(r.usage.output_tokens ?? 0)).toLocaleString()} tokens` : ''}
            </span>
            <span>{r.headline ?? r.error ?? (r.kind === 'plan' ? 'Planning run' : '')}</span>
          </button>
          {open === r.id && (
            detailQ.isLoading ? <Muted>Loading…</Muted>
              : (detailQ.data?.step_results ?? []).map((s) => <StepTable key={s.id} step={s} rows={[]} />)
          )}
        </section>
      ))}
    </Drawer>
  )
}
