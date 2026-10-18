import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { ParametersPage } from './ParametersPage';

interface Call { method: string; path: string; body: unknown }

const KEYS = [
  { key: 'arrival_tolerance_min', label: 'Arrival tolerance', kind: 'minutes', unit: 'min',
    description: 'A truck is on time within this many minutes.', per_carrier: false },
  { key: 'carrier_cutoff', label: 'Carrier cut-off', kind: 'time', unit: 'time',
    description: 'Latest time a carrier may leave.', per_carrier: true },
];
const ROW = { id: 'p1', key: 'arrival_tolerance_min', value: '30', facility_code: '', carrier_code: '',
  effective_from: '2000-01-01', updated_by: 'seed', synced_at: '2026-10-18T00:00:00Z' };

function stub(createStatus = 201, createBody: unknown = { parameter: ROW, sync: { status: 'synced' } }) {
  const calls: Call[] = [];
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET';
    const path = url.replace(/^.*\/api\/v1/, '');
    calls.push({ method, path, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    const json = path === '/parameters/keys' ? KEYS
      : method === 'GET' && path === '/parameters' ? [ROW]
      : method === 'POST' && path === '/parameters' ? createBody : {};
    const status = method === 'POST' && path === '/parameters' ? createStatus : 200;
    return new Response(JSON.stringify(json), { status, headers: { 'Content-Type': 'application/json' } });
  }));
  return calls;
}

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(<QueryClientProvider client={qc}><MemoryRouter><ParametersPage /></MemoryRouter></QueryClientProvider>);
}

afterEach(() => vi.unstubAllGlobals());

describe('ParametersPage', () => {
  it('lists the values with their label and scope', async () => {
    stub();
    renderPage();
    expect(await screen.findByText('Every facility')).toBeInTheDocument();
    expect(screen.getByRole('cell', { name: /Arrival tolerance/ })).toBeInTheDocument();
    expect(screen.getByText('synced')).toBeInTheDocument();
  });

  it('offers a carrier only for per-carrier keys, and posts a new value', async () => {
    const calls = stub();
    renderPage();
    await screen.findByText('Every facility');
    const user = userEvent.setup();
    await user.selectOptions(screen.getByLabelText('Parameter'), 'arrival_tolerance_min');
    expect(screen.queryByLabelText('Carrier')).toBeNull();
    await user.selectOptions(screen.getByLabelText('Parameter'), 'carrier_cutoff');
    expect(screen.getByLabelText('Carrier')).toBeInTheDocument();
    await user.type(screen.getByLabelText('Value'), '18:30');
    await user.type(screen.getByLabelText('Carrier'), 'DHL');
    await user.click(screen.getByRole('button', { name: /Add/ }));
    await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.path === '/parameters')).toBe(true));
    const post = calls.find((c) => c.method === 'POST' && c.path === '/parameters')!;
    expect(post.body).toMatchObject({ key: 'carrier_cutoff', value: '18:30', carrier_code: 'DHL' });
  });

  it('shows the server refusal', async () => {
    stub(422, { detail: 'Carrier cut-off is a time, HH:MM (e.g. 06:00); got \'7pm\'' });
    renderPage();
    await screen.findByText('Every facility');
    const user = userEvent.setup();
    await user.selectOptions(screen.getByLabelText('Parameter'), 'carrier_cutoff');
    await user.type(screen.getByLabelText('Value'), '7pm');
    await user.click(screen.getByRole('button', { name: /Add/ }));
    expect(await screen.findByRole('alert')).toHaveTextContent('HH:MM');
  });
});
