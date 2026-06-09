import { describe, it, expect, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { FormCard } from './FormCard'
import { useToastStore } from '../../store/toast'
import type { FormData } from '../../types/card'

const FORM: FormData = {
  submitLabel: 'Submit request',
  fields: [
    { k: 'asset', label: 'Asset', type: 'select', options: ['Forklift #4', 'Conveyor B'], req: true },
    { k: 'issue', label: 'Issue', type: 'text', placeholder: 'Describe', req: true },
    { k: 'priority', label: 'Priority', type: 'segment', options: ['Low', 'High'] },
    { k: 'notes', label: 'Notes', type: 'textarea' },
  ],
}

beforeEach(() => useToastStore.setState({ toasts: [] }))

describe('FormCard', () => {
  it('renders a labelled control per field and marks required ones', () => {
    render(<FormCard data={FORM} />)
    expect(screen.getByText('Asset')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Submit request' })).toBeInTheDocument()
    expect(screen.getAllByText('*').length).toBe(2)
  })
  it('warns and does not submit when required fields are missing', async () => {
    render(<FormCard data={FORM} />)
    await userEvent.click(screen.getByRole('button', { name: 'Submit request' }))
    expect(useToastStore.getState().toasts.at(-1)?.kind).toBe('warn')
    expect(screen.queryByText('Saved successfully')).not.toBeInTheDocument()
  })
  it('shows the success panel after a valid submit', async () => {
    render(<FormCard data={FORM} />)
    await userEvent.selectOptions(screen.getByRole('combobox'), 'Forklift #4')
    await userEvent.type(screen.getByPlaceholderText('Describe'), 'Broken wheel')
    await userEvent.click(screen.getByRole('button', { name: 'Submit request' }))
    expect(screen.getByText('Saved successfully')).toBeInTheDocument()
    expect(useToastStore.getState().toasts.at(-1)?.kind).toBe('ok')
    expect(screen.getByRole('button', { name: 'Add another' })).toBeInTheDocument()
  })
})
