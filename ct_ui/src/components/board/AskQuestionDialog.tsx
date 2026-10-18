import { useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Modal } from '../ui/Modal'
import { Button } from '../ui/Button'
import { StepList } from '../chat/StepList'
import { InsightCard } from '../cards/InsightCard'
import { insightApi, type InsightEvent } from '../../api/insight'
import { useBoardScope } from '../../lib/boardScope'
import { REFRESH_CHOICES } from '../../lib/insight'
import type { ChatStep } from '../../types/chat'
import type { Card, InsightBinding, InsightResult } from '../../types/card'

export const EXAMPLE_QUESTIONS = [
  'What is the status of picking across all the DCs?',
  'Are there any problems in the inbound process of warehouse 02?',
  'How is loading progressing, and are there any risks of orders being shipped late?',
]
const MAX_QUESTION = 400

function shortTitle(q: string): string {
  const t = q.trim().replace(/\s+/g, ' ')
  return t.length <= 60 ? t : `${t.slice(0, 57).trimEnd()}…`
}

/**
 * Ask a question: the AI question card's set-up. Plan saves the question, streams the
 * planner's trace and shows the first answer; Save closes. Cancel on a card that was
 * just added deletes it, so an abandoned question leaves nothing on the board.
 */
export function AskQuestionDialog({ card, isNew, onClose, onDelete, api = insightApi }: {
  card: Card
  isNew: boolean
  onClose: () => void
  onDelete: () => void
  api?: typeof insightApi
}) {
  const binding = card.insight_binding as InsightBinding | null | undefined
  const scope = useBoardScope()
  const qc = useQueryClient()
  const [question, setQuestion] = useState(binding?.question ?? '')
  const [title, setTitle] = useState(isNew ? '' : card.title)
  const [titleTouched, setTitleTouched] = useState(!isNew)
  const [maxAge, setMaxAge] = useState(binding?.max_age_s ?? 900)
  const [steps, setSteps] = useState<ChatStep[]>([])
  const [result, setResult] = useState<InsightResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [planning, setPlanning] = useState(false)
  const [planned, setPlanned] = useState(false)
  const [hint, setHint] = useState(0)
  const stream = useRef<{ abort: () => void } | null>(null)

  useEffect(() => {
    const t = setInterval(() => setHint((h) => (h + 1) % EXAMPLE_QUESTIONS.length), 4000)
    return () => { clearInterval(t); stream.current?.abort() }
  }, [])

  const shownTitle = titleTouched ? title : shortTitle(question)
  const canPlan = question.trim() !== '' && shownTitle.trim() !== '' && !planning
  const unchanged = !!binding && binding.question === question.trim()

  async function save(): Promise<boolean> {
    try {
      await api.setQuestion(card.id, { title: shownTitle.trim(), question: question.trim(), max_age_s: maxAge })
      return true
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save the question.')
      return false
    }
  }

  async function plan() {
    setError(null); setSteps([]); setResult(null)
    if (!(await save())) return
    setPlanning(true)
    const onEvent = (e: InsightEvent) => {
      if (e.type === 'step') {
        setSteps((prev) => {
          const i = prev.findIndex((s) => s.id === e.data.id)
          if (i === -1) return [...prev, e.data]
          const next = prev.slice(); next[i] = e.data; return next
        })
      } else if (e.type === 'result') setResult(e.data)
      else if (e.type === 'error') setError(e.data.message)
    }
    const handle = api.plan(card.id, scope, onEvent)
    stream.current = handle
    await handle.done
    stream.current = null
    setPlanning(false)
    setPlanned(true)
    void qc.invalidateQueries({ queryKey: ['boards'] })
  }

  async function finish() {
    // A changed refresh or title on an existing question is saved without re-planning.
    if (!planned && !(await save())) return
    void qc.invalidateQueries({ queryKey: ['boards'] })
    onClose()
  }

  function cancel() {
    stream.current?.abort()
    if (isNew && !planned) onDelete()
    onClose()
  }

  const label = { display: 'block', fontSize: 12, fontWeight: 600, color: 'var(--text-soft)', marginBottom: 4 }
  const field = { width: '100%', padding: '8px 10px', borderRadius: 8, border: '1px solid var(--border)', fontSize: 13,
    background: 'var(--surface)', color: 'var(--text)' }
  const row = { marginBottom: 14 }
  const previewBinding: InsightBinding = { question, max_age_s: maxAge, plan_status: result ? 'ok' : (binding?.plan_status ?? 'none') }

  return (
    <Modal open onClose={cancel} title={isNew ? 'Ask a question' : 'Edit question'} subtitle="AI question card">
      <div style={{ minWidth: 380, maxWidth: 560 }}>
        <div style={row}>
          <label style={label} htmlFor="aq-question">Question</label>
          <textarea id="aq-question" style={{ ...field, minHeight: 72, resize: 'vertical' }}
            maxLength={MAX_QUESTION} value={question} placeholder={EXAMPLE_QUESTIONS[hint]}
            onChange={(e) => setQuestion(e.target.value)} />
          <div style={{ fontSize: 11, color: 'var(--text-faint)', textAlign: 'right' }} className="tnum">
            {question.length}/{MAX_QUESTION}</div>
        </div>
        <div style={{ display: 'flex', gap: 12, ...row }}>
          <div style={{ flex: 1 }}>
            <label style={label} htmlFor="aq-title">Title</label>
            <input id="aq-title" style={field} value={shownTitle}
              onChange={(e) => { setTitle(e.target.value); setTitleTouched(true) }} />
          </div>
          <div>
            <label style={label} htmlFor="aq-refresh">Refresh</label>
            <select id="aq-refresh" style={field} value={maxAge} onChange={(e) => setMaxAge(Number(e.target.value))}>
              {REFRESH_CHOICES.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
            </select>
          </div>
        </div>
        <p style={{ fontSize: 12, color: 'var(--text-faint)', margin: '0 0 14px' }}>
          The card follows this board's variables (Date, facility, ...).
        </p>

        {(planning || steps.length > 0) && !result && <StepList steps={steps} />}
        {result && (
          <div style={{ border: '1px solid var(--border)', borderRadius: 10, padding: 12, marginBottom: 14 }}>
            <InsightCard result={result} binding={previewBinding} />
          </div>
        )}
        {error && <p className="insight-error" role="alert">{error}</p>}

        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
          <Button variant="ghost" onClick={cancel}>Cancel</Button>
          {(!planned || !result) && (
            <Button variant={unchanged && !isNew ? 'ghost' : undefined} onClick={() => void plan()} disabled={!canPlan}>
              {planning ? 'Planning…' : planned ? 'Plan again' : 'Plan'}
            </Button>
          )}
          {(planned || (unchanged && !isNew)) && (
            <Button onClick={() => void finish()} disabled={planning}>Save</Button>
          )}
        </div>
      </div>
    </Modal>
  )
}
