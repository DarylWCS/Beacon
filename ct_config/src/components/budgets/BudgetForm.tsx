import { useMemo, useState } from 'react';
import { Input } from '../common/Input';
import { Select } from '../common/Select';
import { TextArea } from '../common/TextArea';
import { Button } from '../common/Button';
import { FormField } from '../common/FormField';
import { useBudgetActivities, useBudgetWarehouses } from '../../hooks/useBudgets';
import {
  PERIOD_TYPES, lastDay, perDay, periodLabel, snapStart, startProblem, valueProblem,
} from '../../lib/budgetPeriods';
import type { Budget, BudgetCreate, BudgetProblem, PeriodType } from '../../types/budget';

interface BudgetFormProps {
  /** Editing: the key fields are read-only (a key cannot change in place, plan B7). */
  existing?: Budget;
  onSubmit: (values: BudgetCreate) => Promise<unknown>;
  loading?: boolean;
  /** Problems the server returned for the last save. */
  problems?: BudgetProblem[];
}

const EMPTY: BudgetCreate = {
  company_code: '', facility_code: '', warehouse_code: '', section_code: '', activity_code: '',
  period_type: 'month', period_start: snapStart('month', new Date().toISOString().slice(0, 10)),
  budget_value: '', notes: '',
};

const card: React.CSSProperties = {
  background: 'var(--c-bg-card)', border: '1px solid var(--c-border)', borderRadius: 12, padding: 20,
};
const hint: React.CSSProperties = { fontSize: 12, color: 'var(--c-text-muted)', marginTop: 4 };

export function BudgetForm({ existing, onSubmit, loading, problems = [] }: BudgetFormProps) {
  const editing = !!existing;
  const [v, setV] = useState<BudgetCreate>(() => existing
    ? { ...existing, budget_value: String(existing.budget_value), notes: existing.notes ?? '' }
    : EMPTY);
  const [touched, setTouched] = useState(false);

  const { data: activities = [] } = useBudgetActivities();
  const { data: whs } = useBudgetWarehouses();
  const warehouses = whs?.warehouses ?? [];
  const warehouseKey = `${v.company_code}|${v.facility_code}|${v.warehouse_code}`;
  const activity = activities.find((a) => a.code === v.activity_code);

  const set = (patch: Partial<BudgetCreate>) => setV((cur) => ({ ...cur, ...patch }));

  const errors = useMemo(() => {
    const e: Partial<Record<keyof BudgetCreate, string>> = {};
    if (!v.company_code || !v.facility_code || !v.warehouse_code) e.warehouse_code = 'choose a warehouse';
    if (!v.activity_code) e.activity_code = 'choose an activity';
    const sp = startProblem(v.period_type, v.period_start);
    if (sp) e.period_start = sp;
    const vp = valueProblem(v.budget_value);
    if (vp) e.budget_value = vp;
    return e;
  }, [v]);

  const serverProblem = (field: string) => problems.find((p) => p.field === field)?.message;

  async function submit(ev: React.FormEvent) {
    ev.preventDefault();
    setTouched(true);
    if (Object.keys(errors).length) return;
    await onSubmit({ ...v, budget_value: v.budget_value.trim(), notes: v.notes?.trim() || null });
  }

  const show = (k: keyof BudgetCreate) => (touched ? errors[k] : undefined);

  return (
    <form onSubmit={submit} noValidate style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <div style={card}>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 16 }}>
          {warehouses.length > 0 && !editing ? (
            <Select
              label="Warehouse"
              aria-label="Warehouse"
              value={v.warehouse_code ? warehouseKey : ''}
              placeholder="Choose a warehouse"
              onChange={(e) => {
                const [company_code = '', facility_code = '', warehouse_code = ''] = e.target.value.split('|');
                set({ company_code, facility_code, warehouse_code });
              }}
              options={warehouses.map((w) => ({
                value: `${w.company_code}|${w.facility_code}|${w.warehouse_code}`,
                label: `${w.company_code} · facility ${w.facility_code} · warehouse ${w.warehouse_code}`,
              }))}
              error={show('warehouse_code')}
            />
          ) : (
            <>
              <Input label="Company" aria-label="Company" value={v.company_code} disabled={editing}
                     onChange={(e) => set({ company_code: e.target.value })} />
              <Input label="Facility" aria-label="Facility" value={v.facility_code} disabled={editing}
                     onChange={(e) => set({ facility_code: e.target.value })} />
              <Input label="Warehouse" aria-label="Warehouse" value={v.warehouse_code} disabled={editing}
                     onChange={(e) => set({ warehouse_code: e.target.value })} error={show('warehouse_code')} />
            </>
          )}
          <div>
            <Input label="Section" aria-label="Section" value={v.section_code} disabled={editing}
                   placeholder="blank = whole warehouse" onChange={(e) => set({ section_code: e.target.value })} />
            <p style={hint}>Leave blank for the whole warehouse.</p>
          </div>
          <Select
            label="Activity"
            aria-label="Activity"
            value={v.activity_code}
            disabled={editing}
            placeholder="Choose an activity"
            onChange={(e) => set({ activity_code: e.target.value })}
            options={activities.map((a) => ({ value: a.code, label: `${a.display_name} (${a.unit})` }))}
            error={show('activity_code')}
          />
        </div>
        {!editing && whs && !whs.available && (
          <p style={{ ...hint, color: '#ca8a04' }}>
            The warehouse list could not be loaded from ClickHouse, so type the codes.
          </p>
        )}
      </div>

      <div style={card}>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 16 }}>
          <Select
            label="Period"
            aria-label="Period type"
            value={v.period_type}
            disabled={editing}
            onChange={(e) => {
              const period_type = e.target.value as PeriodType;
              set({ period_type, period_start: snapStart(period_type, v.period_start) });
            }}
            options={PERIOD_TYPES}
          />
          <div>
            <Input
              label="Starts"
              aria-label="Period start"
              type="date"
              value={v.period_start}
              disabled={editing}
              onChange={(e) => set({ period_start: e.target.value })}
              onBlur={(e) => set({ period_start: snapStart(v.period_type, e.target.value) })}
              error={show('period_start') ?? serverProblem('period_start')}
            />
            {!errors.period_start && (
              <p style={hint}>
                {periodLabel(v.period_type, v.period_start)}
                {v.period_type !== 'day' && ` · ${v.period_start} to ${lastDay(v.period_type, v.period_start)}`}
              </p>
            )}
          </div>
          <div>
            <Input
              label={`Budget${activity ? ` (${activity.unit})` : ''}`}
              aria-label="Budget value"
              inputMode="decimal"
              value={v.budget_value}
              onChange={(e) => set({ budget_value: e.target.value })}
              error={show('budget_value')}
            />
            {!errors.budget_value && v.period_type !== 'day' && (
              <p style={hint}>about {perDay(v.budget_value, v.period_type, v.period_start)} a day</p>
            )}
          </div>
        </div>
        <div style={{ marginTop: 16 }}>
          <FormField label="Notes">
            <TextArea aria-label="Notes" rows={2} value={v.notes ?? ''} onChange={(e) => set({ notes: e.target.value })} />
          </FormField>
        </div>
      </div>

      {problems.length > 0 && (
        <div role="alert" style={{ ...card, borderColor: '#fecaca', background: '#fef2f2' }}>
          {problems.map((p, i) => (
            <p key={i} style={{ margin: 0, fontSize: 13, color: '#b91c1c' }}>{p.message}</p>
          ))}
        </div>
      )}

      <div className="flex justify-end">
        <Button type="submit" loading={loading}>{editing ? 'Save changes' : 'Create budget'}</Button>
      </div>
    </form>
  );
}
