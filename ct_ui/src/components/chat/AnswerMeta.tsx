import { useEffect, useRef, useState } from 'react'
import { Icon } from '../ui/Icon'
import { StepList } from './StepList'
import { answerSummary } from '../../lib/answerSummary'
import type { ChatMessage } from '../../types/chat'

/** The line over an answer: "Beacon · ran 2 measures and 1 query · 3.1 s". The steps are
 *  behind it, and in view by themselves until the answer has something to say. */
export function AnswerMeta({ message: m }: { message: ChatMessage }) {
  const [chosen, setChosen] = useState<boolean | null>(null)
  const seconds = useAnswerTime(!!m.streaming)
  const steps = m.steps ?? []
  const line = ['Beacon', answerSummary(m), seconds !== null && `${seconds.toFixed(1)} s`].filter(Boolean).join(' · ')
  if (!steps.length) return <p className="answer-meta">{line}</p>
  const open = chosen ?? !m.text
  return (
    <div>
      <button type="button" className="answer-meta" aria-expanded={open} onClick={() => setChosen(!open)}>
        {line}<Icon name={open ? 'chevronDown' : 'chevronRight'} size={12} />
      </button>
      {open && <StepList steps={steps} />}
    </div>
  )
}

/** How long the answer took, for one that was watched arriving. The server does not store
 *  it, so an answer read back later has none. */
function useAnswerTime(streaming: boolean): number | null {
  const from = useRef<number | null>(null)
  const [seconds, setSeconds] = useState<number | null>(null)
  useEffect(() => {
    if (streaming) {
      from.current = performance.now()
      setSeconds(null)
    } else if (from.current !== null) {
      setSeconds((performance.now() - from.current) / 1000)
      from.current = null
    }
  }, [streaming])
  return seconds
}
