import { ConnectReportDialog } from './ConnectReportDialog'
import { reportOptions } from '../../api/reports'
import { useBindReport, useReports } from '../../hooks/useReports'
import { useToastStore } from '../../store/toast'
import type { Card } from '../../types/card'

export function ConnectReportDialogContainer({ card, onClose }: { card: Card; onClose: () => void }) {
  const reportsQ = useReports()
  const bind = useBindReport()
  const push = useToastStore((s) => s.push)
  return (
    <ConnectReportDialog
      card={card}
      reports={reportsQ.data ?? []}
      loadOptions={(id, name, values) => {
        const others = { ...values }
        delete others[name]
        return reportOptions(id, name, others)
      }}
      busy={bind.isPending}
      error={reportsQ.isError ? 'Could not load reports' : null}
      onSubmit={({ title, binding }) => {
        // A one-column card is too narrow for a table; open it full width.
        bind.mutate({ cardId: card.id, title, binding, span: card.span < 2 ? 4 : undefined }, {
          onSuccess: () => { push('Report connected', 'ok'); onClose() },
          onError: (e) => push(e instanceof Error ? e.message : 'Could not connect report', 'neutral'),
        })
      }}
      onClose={onClose}
    />
  )
}
