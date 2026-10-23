import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import { CardBody } from './CardBody'
import type { Card } from '../../types/card'
import * as hook from '../../hooks/useMetricValue'
import * as queryHook from '../../hooks/useCardQuery'

function card(type: Card['type'], data: Card['data']): Card {
  return { id: 'c1', key: 'k', type, title: 'T', span: type === 'kpi' || type === 'donut' ? 1 : 2, position: 0, data }
}

function makeCard(over: Partial<Card>): Card {
  return {
    id: 'x', key: 'k', type: 'bar', title: 'T', span: 1, position: 0,
    data: { labels: ['a'], values: [1] }, ...over,
  } as Card
}

describe('CardBody', () => {
  it('asks for a report on an empty table card', () => {
    render(<CardBody card={card('table', { cols: [], rows: [] })} />)
    expect(screen.getByText(/No report yet/)).toBeInTheDocument()
  })
  it('routes kpi → value', () => {
    render(<CardBody card={card('kpi', { value: '94.2', unit: '%', delta: 1, deltaLabel: 'x', spark: [1, 2], good: 'up', foot: 'f' })} />)
    expect(screen.getByText('94.2')).toBeInTheDocument()
  })
  it('routes donut → total', () => {
    render(<CardBody card={card('donut', { segments: [{ name: 'A', value: 60 }, { name: 'B', value: 40 }] })} />)
    expect(screen.getByText('100%')).toBeInTheDocument()
  })
  it('routes table → cell', () => {
    render(<CardBody card={card('table', { cols: [{ k: 'a', label: 'A' }], rows: [{ a: 'hello' }] })} />)
    expect(screen.getByText('hello')).toBeInTheDocument()
  })
  it('routes form → submit button', () => {
    render(<CardBody card={card('form', { submitLabel: 'Go', fields: [] })} />)
    expect(screen.getByRole('button', { name: 'Go' })).toBeInTheDocument()
  })
})

describe('CardBody binding states', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
    // Default mock for all tests — live wrappers need this to avoid QueryClient errors
    vi.spyOn(hook, 'useMetricValue').mockReturnValue({
      data: undefined, isLoading: true, isError: false,
    } as ReturnType<typeof hook.useMetricValue>)
  })

  it('renders the static card when unbound', () => {
    render(<CardBody card={makeCard({ type: 'bar' })} />)
    expect(screen.queryByTestId('card-coming-soon')).toBeNull()
  })

  it('routes a bound line card to the live line wrapper', () => {
    render(<CardBody card={makeCard({ type: 'line', metric_binding: { metric_id: 'm', window: '24h', bucket: '1h' } })} />)
    expect(screen.queryByTestId('card-coming-soon')).toBeNull()
    expect(screen.getByTestId('card-loading')).toBeInTheDocument()
  })

  it('routes a bound bar card to the live bar wrapper', () => {
    render(<CardBody card={makeCard({ type: 'bar', metric_binding: { metric_id: 'm', window: '24h', bucket: '1h', group_by: 'Warehouse' } })} />)
    expect(screen.queryByTestId('card-coming-soon')).toBeNull()
    expect(screen.getByTestId('card-loading')).toBeInTheDocument()
  })

  it('routes a bound donut card to the live donut wrapper', () => {
    render(<CardBody card={makeCard({ type: 'donut', metric_binding: { metric_id: 'm', window: '24h', bucket: '1h', group_by: 'Warehouse' } })} />)
    expect(screen.queryByTestId('card-coming-soon')).toBeNull()
    expect(screen.getByTestId('card-loading')).toBeInTheDocument()
  })

  it('still shows coming-soon for a bound table card', () => {
    render(<CardBody card={makeCard({ type: 'table', metric_binding: { metric_id: 'm', window: '24h', bucket: '1h' } })} />)
    expect(screen.getByTestId('card-coming-soon')).toBeInTheDocument()
  })
})

describe('CardBody query-bound cards', () => {
  const binding = { sql: 'SELECT 1', refresh_s: 60 }

  beforeEach(() => {
    vi.restoreAllMocks()
    vi.spyOn(hook, 'useMetricValue').mockReturnValue({
      data: undefined, isLoading: true, isError: false,
    } as ReturnType<typeof hook.useMetricValue>)
  })

  it('routes a query-bound kpi to the live query wrapper and draws the shaped data', () => {
    vi.spyOn(queryHook, 'useCardQuery').mockReturnValue({
      data: { value: '1,200', unit: 'tasks', delta: 20, deltaLabel: 'vs yesterday', spark: [], good: 'up', foot: 'Open tasks' },
      isLoading: false, isError: false, error: null,
    } as unknown as ReturnType<typeof queryHook.useCardQuery>)
    render(<CardBody card={makeCard({ type: 'kpi', query_binding: binding })} />)
    expect(screen.getByText('1,200')).toBeInTheDocument()
    expect(screen.getByTitle('Open tasks')).toBeInTheDocument()
  })

  it('shows the loading state while a query-bound bar card fetches', () => {
    vi.spyOn(queryHook, 'useCardQuery').mockReturnValue({
      data: undefined, isLoading: true, isError: false, error: null,
    } as unknown as ReturnType<typeof queryHook.useCardQuery>)
    render(<CardBody card={makeCard({ type: 'bar', query_binding: binding })} />)
    expect(screen.getByTestId('query-loading')).toBeInTheDocument()
  })

  it('surfaces the server message when the stored query no longer fits', () => {
    vi.spyOn(queryHook, 'useCardQuery').mockReturnValue({
      data: undefined, isLoading: false, isError: true, error: new Error('no longer fits a bar card'),
    } as unknown as ReturnType<typeof queryHook.useCardQuery>)
    render(<CardBody card={makeCard({ type: 'bar', query_binding: binding })} />)
    expect(screen.getByTestId('query-error')).toHaveTextContent('no longer fits a bar card')
  })

  it('prefers the query binding when a card carries both bindings', () => {
    vi.spyOn(queryHook, 'useCardQuery').mockReturnValue({
      data: { segments: [{ name: 'A', value: 60 }, { name: 'B', value: 40 }] },
      isLoading: false, isError: false, error: null,
    } as unknown as ReturnType<typeof queryHook.useCardQuery>)
    render(<CardBody card={makeCard({ type: 'donut', query_binding: binding,
      metric_binding: { metric_id: 'm', window: '24h', bucket: '1h', group_by: 'Warehouse' } })} />)
    expect(screen.getByText('100%')).toBeInTheDocument()
    expect(screen.queryByTestId('card-loading')).toBeNull()
  })
})
