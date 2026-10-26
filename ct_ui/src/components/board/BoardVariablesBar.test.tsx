import { describe, it, expect, vi } from 'vitest'
import { screen, fireEvent, waitFor } from '@testing-library/react'
import { BoardVariablesBar } from './BoardVariablesBar'
import { renderWithClient } from '../../test/queryWrapper'
import type { BoardVariable } from '../../types/board'

vi.mock('../../api/metrics', () => ({
  listMetrics: vi.fn().mockResolvedValue([
    { id: 'uph', display_name: 'UPH', unit: '', formula: 'a', breakdowns: ['facility', 'warehouse'] },
  ]),
  getDimensionValues: vi.fn().mockResolvedValue(['01', '02']),
}))

/** A variable is a button in the toolbar; its field opens in a popover. */
const open = (name: RegExp) => fireEvent.click(screen.getByRole('button', { name }))

function setup(variables: BoardVariable[], metricIds = ['uph']) {
  const onChange = vi.fn()
  renderWithClient(<BoardVariablesBar variables={variables} onChange={onChange} metricIds={metricIds} />)
  return { onChange }
}

describe('BoardVariablesBar', () => {
  it('adds a variable from the menu', () => {
    const { onChange } = setup([])
    fireEvent.click(screen.getByRole('button', { name: /^variable$/i }))
    fireEvent.click(screen.getByRole('button', { name: 'Facility' }))
    expect(onChange).toHaveBeenCalledWith([{ key: 'facility', label: 'Facility', value: null }])
  })

  it('adds another breakdown by name, refusing a bad one', () => {
    const { onChange } = setup([{ key: 'facility', value: null }])
    fireEvent.click(screen.getByRole('button', { name: /^variable$/i }))
    fireEvent.change(screen.getByLabelText('Other breakdown'), { target: { value: 'Aisle no' } })
    expect(screen.getByRole('button', { name: 'Add' })).toBeDisabled()
    fireEvent.change(screen.getByLabelText('Other breakdown'), { target: { value: 'aisle' } })
    fireEvent.click(screen.getByRole('button', { name: 'Add' }))
    expect(onChange).toHaveBeenCalledWith([{ key: 'facility', value: null }, { key: 'aisle', label: null, value: null }])
  })

  it('applies a typed value on Enter, not on every keystroke', () => {
    const { onChange } = setup([{ key: 'warehouse', label: 'Warehouse', value: null }])
    open(/^Warehouse: All$/)
    const input = screen.getByLabelText('Warehouse')
    fireEvent.change(input, { target: { value: '01' } })
    expect(onChange).not.toHaveBeenCalled()
    fireEvent.keyDown(input, { key: 'Enter' })
    expect(onChange).toHaveBeenCalledWith([{ key: 'warehouse', label: 'Warehouse', value: '01' }])
  })

  it('suggests values from a metric on the board split that way', async () => {
    setup([{ key: 'warehouse', value: null }])
    open(/^Warehouse/)
    await waitFor(() => expect(document.querySelectorAll('#bv-options-warehouse option')).toHaveLength(2))
  })

  it('sets and clears the Date', () => {
    const { onChange } = setup([{ key: 'date', label: 'Date', value: '2026-10-10' }])
    open(/^Date: 10 Oct$/)
    fireEvent.click(screen.getByRole('button', { name: 'Clear Date' }))
    expect(onChange).toHaveBeenCalledWith([{ key: 'date', label: 'Date', value: null }])
  })

  it('removes a variable', () => {
    const { onChange } = setup([{ key: 'date', value: null }, { key: 'facility', value: '1' }])
    open(/^Facility: 1$/)
    fireEvent.click(screen.getByRole('button', { name: 'Remove Facility variable' }))
    expect(onChange).toHaveBeenCalledWith([{ key: 'date', value: null }])
  })

  it('shows each variable as a button saying its value, or what unset means', () => {
    setup([{ key: 'date', value: null }, { key: 'facility', value: '1' }, { key: 'warehouse', value: null }])
    expect(screen.getByRole('button', { name: 'Date: Today' })).toHaveTextContent('Date · Today')
    expect(screen.getByRole('button', { name: 'Facility: 1' })).toHaveTextContent('Facility · 1')
    expect(screen.getByRole('button', { name: 'Warehouse: All' })).toBeInTheDocument()
    expect(screen.queryByLabelText('Warehouse')).toBeNull()   // the field opens on click
  })
})
