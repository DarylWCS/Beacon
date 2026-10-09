import { BindMetricDialog } from './BindMetricDialog'
import { useMetrics, useAccumulators, useCreateMetric, useBindCard, useEventTypes } from '../../hooks/useMetrics'
import { useToastStore } from '../../store/toast'
import { getDimensionValues } from '../../api/metrics'
import type { Card, MetricBinding } from '../../types/card'

export function BindMetricDialogContainer({ card, onClose }: { card: Card; onClose: () => void }) {
  const metricsQ = useMetrics()
  const accsQ = useAccumulators()
  const eventTypesQ = useEventTypes()
  const createMetric = useCreateMetric()
  const bindCard = useBindCard()
  const push = useToastStore((s) => s.push)

  const eventTypeFields = Object.fromEntries(
    (eventTypesQ.data ?? []).map((et) => [et.name, et.fields.map((f) => f.name)]),
  )

  return (
    <BindMetricDialog
      card={card}
      metrics={metricsQ.data ?? []}
      accumulators={accsQ.data ?? []}
      eventTypeFields={eventTypeFields}
      busy={bindCard.isPending}
      error={metricsQ.isError ? 'Could not load metrics' : null}
      onCreateMetric={(m) => createMetric.mutateAsync(m)}
      loadDimensionValues={getDimensionValues}
      onSubmit={({ type, title, binding }: { type: string; title: string; binding: MetricBinding }) => {
        bindCard.mutate({ cardId: card.id, type, title, binding }, {
          onSuccess: () => { push('Metric connected', 'ok'); onClose() },
          onError: () => push('Could not connect metric', 'neutral'),
        })
      }}
      onClose={onClose}
    />
  )
}
