import { BindMetricDialog } from './BindMetricDialog'
import { useMetrics, useAccumulators, useCreateMetric, useBindCard } from '../../hooks/useMetrics'
import { useToastStore } from '../../store/toast'
import type { Card, MetricBinding } from '../../types/card'

export function BindMetricDialogContainer({ card, onClose }: { card: Card; onClose: () => void }) {
  const metricsQ = useMetrics()
  const accsQ = useAccumulators()
  const createMetric = useCreateMetric()
  const bindCard = useBindCard()
  const push = useToastStore((s) => s.push)

  return (
    <BindMetricDialog
      card={card}
      metrics={metricsQ.data ?? []}
      accumulators={accsQ.data ?? []}
      busy={bindCard.isPending}
      error={metricsQ.isError ? 'Could not load metrics' : null}
      onCreateMetric={(m) => createMetric.mutateAsync(m)}
      onSubmit={({ title, binding }: { title: string; binding: MetricBinding }) => {
        bindCard.mutate({ cardId: card.id, title, binding }, {
          onSuccess: () => { push('Metric connected', 'ok'); onClose() },
          onError: () => push('Could not connect metric', 'neutral'),
        })
      }}
      onClose={onClose}
    />
  )
}
