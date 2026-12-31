import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithClient } from '../../test/queryWrapper'
import * as api from '../../api/metrics'
import { RulesPage } from './RulesPage'

const narrow = (matches: boolean) => vi.stubGlobal('matchMedia', () => ({ matches, addEventListener: vi.fn(), removeEventListener: vi.fn() }))
const button = (name: string, within_?: HTMLElement) => (within_ ? within(within_) : screen).getByRole('button', { name })
const row = (text: RegExp) => screen.getAllByRole('listitem').find((li) => text.test(li.textContent ?? ''))!
const field = (name: string | RegExp) => screen.getByLabelText(name)

beforeEach(() => {
  vi.restoreAllMocks()
  narrow(false)
  vi.spyOn(api, 'listMetrics').mockResolvedValue([
    { id: 'fill', display_name: 'Order fill rate', unit: '%', formula: '', breakdowns: ['facility'] },
    { id: 'var', display_name: 'Count variance', unit: '%', formula: '' },
  ])
  vi.spyOn(api, 'getDimensionValues').mockResolvedValue(['DC-South'])
  vi.spyOn(api, 'getMetricValue').mockResolvedValue({ metric: 'fill', display_name: '', unit: '%', spark: [97, 99, 99] })
})

describe('RulesPage', () => {
  it('says it is a preview, and counts the rules that are on', async () => {
    renderWithClient(<RulesPage />)
    expect(screen.getByText('AI rules · Preview · 3 on · 1 suggested')).toBeInTheDocument()
    expect(screen.getByText(/Nothing here runs yet/)).toBeInTheDocument()
    const on = button('On', row(/days of cover/))
    expect(on).toHaveAttribute('aria-pressed', 'true')
    expect(on).toHaveAccessibleDescription(/days of cover/)
    await userEvent.click(on)
    expect(button('Off', row(/days of cover/))).toHaveAttribute('aria-pressed', 'false')
    expect(screen.getByText('AI rules · Preview · 2 on · 1 suggested')).toBeInTheDocument()
  })

  it('turns a suggestion on as a rule', async () => {
    renderWithClient(<RulesPage />)
    await userEvent.click(button('Turn on'))
    expect(screen.queryByText('Beacon suggests')).toBeNull()
    expect(button('On', row(/lane/))).toBeInTheDocument()
    expect(row(/lane/)).toHaveTextContent('Asks first')
    expect(screen.getByText('AI rules · Preview · 4 on')).toBeInTheDocument()
  })

  it('dismisses a suggestion', async () => {
    renderWithClient(<RulesPage />)
    await userEvent.click(button('Dismiss'))
    expect(screen.getAllByRole('listitem')).toHaveLength(3)
  })

  it('reads a new rule from the words, checks it against real days, and saves it', async () => {
    renderWithClient(<RulesPage />)
    expect(button('Save rule')).toBeDisabled()
    expect(button('Ask me first')).toHaveAttribute('aria-pressed', 'true')
    await userEvent.type(field('Say it in your own words'), 'Tell me when fill rate drops under 98%')
    await waitFor(() => expect(field('When')).toHaveValue('fill'))
    expect(field('Value (%)')).toHaveValue('98')
    expect(await screen.findByText(/would have fired on 1 day, going by the overall figure/)).toBeInTheDocument()

    await screen.findByRole('option', { name: 'DC-South' })
    await userEvent.selectOptions(field('For'), 'DC-South')
    await waitFor(() => expect(api.getMetricValue).toHaveBeenLastCalledWith(
      expect.objectContaining({ metric_id: 'fill', bucket: '1d', filters: { facility: 'DC-South' } }), false, expect.anything(), false))
    await userEvent.click(button('Run on its own'))
    await userEvent.click(button('Save rule'))

    const saved = row(/for DC-South/)
    expect(saved).toHaveTextContent('When order fill rate is under 98% for DC-South, raise an alert for me.Runs on its own')
    expect(field('Say it in your own words')).toHaveValue('')   // ready for the next one
  })

  it('keeps what the reader set when the words change', async () => {
    renderWithClient(<RulesPage />)
    await screen.findByRole('option', { name: 'Count variance' })
    await userEvent.selectOptions(field('When'), 'var')
    await userEvent.type(field('Say it in your own words'), 'fill rate over 3')
    expect(field('When')).toHaveValue('var')
    expect(field('Is')).toHaveValue('over')
  })

  it('edits how a rule runs without losing its sentence', async () => {
    renderWithClient(<RulesPage />)
    await userEvent.click(button('Edit', row(/Monday/)))
    expect(screen.getByRole('heading', { name: 'Edit rule' })).toBeInTheDocument()
    await userEvent.click(button('Ask me first'))
    await userEvent.click(button('Save rule'))
    expect(row(/Every Monday, build the weekly ops digest/)).toHaveTextContent('Asks first · last ran Monday')
    expect(screen.getByRole('heading', { name: 'New rule' })).toBeInTheDocument()
  })

  it('opens the new rule as a drawer where there is no room beside the list', async () => {
    narrow(true)
    renderWithClient(<RulesPage />)
    expect(screen.queryByRole('dialog')).toBeNull()
    await userEvent.click(button('New rule'))
    expect(screen.getByRole('dialog', { name: 'New rule' })).toBeInTheDocument()
  })
})
