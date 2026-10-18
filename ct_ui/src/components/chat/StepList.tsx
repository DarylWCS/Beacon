import { Icon } from '../ui/Icon'
import type { ChatStep } from '../../types/chat'

/** The trace of tool calls: the chat's, and an AI question card's while it plans. */
export function StepList({ steps }: { steps: ChatStep[] }) {
  if (!steps.length) return null
  return (
    <div className="chat-steps">
      {steps.map((s) => (
        <div key={s.id} className={`chat-step ${s.status}`}>
          <span className="chat-step-dot">
            {s.status === 'running' && <span className="spin" />}
            {s.status === 'done' && <Icon name="check" size={9} stroke={3} />}
            {s.status === 'error' && <Icon name="alert" size={9} stroke={2.5} />}
          </span>
          <span className="mono chat-step-label">{s.label}</span>
        </div>
      ))}
    </div>
  )
}
