import { useCallback, useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { insightApi, type InsightEvent } from '../../api/insight'
import { useBoardScope } from '../../lib/boardScope'
import { hasAnswer, isStale, scopeKey, useInsightRequests } from '../../lib/insight'
import { InsightCard } from './InsightCard'
import { InsightEvidenceDrawer } from './InsightEvidenceDrawer'
import type { ChatStep } from '../../types/chat'
import type { Card, InsightBinding, InsightResult } from '../../types/card'

const CHECK_EVERY_MS = 60_000

/** Today as YYYY-MM-DD in the browser's zone; the server holds the authoritative date. */
function todayLocal(): string {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

/**
 * The live AI question card.
 *
 * It starts from the answer stored on the card (`card.data`, the board's saved
 * variables), so a board opens with every answer at once. It asks the server for a new
 * one only when that answer is older than the card's max_age_s, when the viewer has
 * other board values on screen than the ones it was computed for, or when Refresh or
 * Re-plan is chosen. The server applies the same freshness rule and serves a cached
 * answer to a second tab, so two viewers never pay for the same run.
 */
export function InsightCardLive({ card, onOpenChat }: { card: Card; onOpenChat?: () => void }) {
  const binding = card.insight_binding as InsightBinding
  const scope = useBoardScope()
  const key = scopeKey(scope)
  const qc = useQueryClient()
  const stored = hasAnswer(card.data) && (card.data.scope_key ?? key) === key ? card.data : null

  const [result, setResult] = useState<InsightResult | null>(stored)
  const [running, setRunning] = useState(false)
  const [steps, setSteps] = useState<ChatStep[]>([])
  const [error, setError] = useState<string | null>(binding.plan_status === 'failed' ? binding.plan_error ?? null : null)
  const [evidence, setEvidence] = useState<number | 'all' | null>(null)
  const stream = useRef<{ abort: () => void } | null>(null)
  const runningRef = useRef(false)

  const onEvent = useCallback((e: InsightEvent) => {
    if (e.type === 'step') {
      setSteps((prev) => {
        const i = prev.findIndex((s) => s.id === e.data.id)
        if (i === -1) return [...prev, e.data]
        const next = prev.slice(); next[i] = e.data; return next
      })
    } else if (e.type === 'result') {
      setResult(e.data); setError(null)
    } else if (e.type === 'error') {
      setError(e.data.message)
      if (e.data.kind === 'plan') void qc.invalidateQueries({ queryKey: ['boards'] })
    } else if (e.type === 'plan') {
      void qc.invalidateQueries({ queryKey: ['boards'] })
    }
  }, [qc])

  const start = useCallback((kind: 'run' | 'plan', force: boolean, auto = false) => {
    if (runningRef.current) return
    runningRef.current = true
    setRunning(true); setSteps([])
    const handle = kind === 'plan'
      ? insightApi.plan(card.id, scope, onEvent, auto)
      : insightApi.run(card.id, scope, force, onEvent)
    stream.current = handle
    void handle.done.finally(() => {
      runningRef.current = false
      setRunning(false)
      stream.current = null
      if (kind === 'plan') void qc.invalidateQueries({ queryKey: ['boards'] })
    })
  }, [card.id, scope, onEvent, qc])

  // A different scope on screen starts from that scope's answer, not this one.
  useEffect(() => { setResult(stored) }, [key]) // eslint-disable-line react-hooks/exhaustive-deps
  // The stored answer moved on (another tab, a planning run): take it.
  useEffect(() => {
    if (stored && (!result || (stored.computed_at ?? '') > (result.computed_at ?? ''))) setResult(stored)
  }, [stored?.computed_at]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    setError(binding.plan_status === 'failed' ? binding.plan_error ?? null : null)
  }, [binding.plan_status, binding.plan_error])

  // Stale or missing: answer. Checked on open, when the scope changes, and every minute.
  const resultRef = useRef(result); resultRef.current = result
  useEffect(() => {
    if (binding.plan_status !== 'ok') return
    const check = () => {
      const r = resultRef.current
      if (!runningRef.current && (r === null ? true : isStale(r, binding))) start('run', false)
    }
    check()
    const t = setInterval(check, CHECK_EVERY_MS)
    return () => clearInterval(t)
  }, [binding.plan_status, binding.max_age_s, key, start]) // eslint-disable-line react-hooks/exhaustive-deps

  // A card the assistant made plans itself once; a card whose plan failed (a table or a
  // metric moved under it) re-plans itself at most once a day -- the server keeps count.
  const autoTried = useRef(false)
  useEffect(() => {
    if (autoTried.current) return
    if (binding.plan_status === 'none' && binding.auto_plan) {
      autoTried.current = true
      start('plan', true)
    } else if (binding.plan_status === 'failed' && binding.auto_replan_on !== todayLocal()) {
      autoTried.current = true
      start('plan', true, true)
    }
  }, [binding.plan_status, binding.auto_plan, binding.auto_replan_on, start])

  // Refresh / Re-plan chosen in the card menu.
  const req = useInsightRequests((s) => s.requests[card.id])
  const seen = useRef(req?.n ?? 0)
  useEffect(() => {
    if (!req || req.n === seen.current) return
    seen.current = req.n
    start(req.kind, true)
  }, [req, start])

  useEffect(() => () => stream.current?.abort(), [])

  return (
    <>
      <InsightCard
        result={result} binding={binding} running={running} steps={steps} error={error}
        onRefresh={binding.plan_status === 'ok' ? () => start('run', true) : undefined}
        onReplan={() => start('plan', true)}
        onPlan={() => start('plan', true)}
        onEvidence={setEvidence}
        onOpenChat={onOpenChat}
      />
      {evidence !== null && result && (
        <InsightEvidenceDrawer cardId={card.id} result={result} finding={evidence}
          onClose={() => setEvidence(null)} />
      )}
    </>
  )
}
