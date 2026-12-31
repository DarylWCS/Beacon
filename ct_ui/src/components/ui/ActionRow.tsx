import { Button } from './Button'

/** The next steps under a finding: the first is the main button, the rest are outlined. */
export function ActionRow({ labels, onAction }: { labels: string[]; onAction: (label: string) => void }) {
  if (labels.length === 0) return null
  return (
    <div className="action-row">
      {labels.map((label, i) => (
        <Button key={label} variant={i === 0 ? 'primary' : 'outline'} onClick={() => onAction(label)}>{label}</Button>
      ))}
    </div>
  )
}
