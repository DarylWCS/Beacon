import { useEffect, useMemo, type ReactNode } from 'react';
import { useFieldArray, useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { Eye, Plus, X } from 'lucide-react';
import {
  accumulatorSchema, EMPTY_MEASURE, toFormValues, toPayload, type AccumulatorFormValues,
} from '../../lib/schemas/accumulator';
import { ACCUMULATOR_TYPES, AGGREGATE_LABELS, DETAIL_LEVEL_LABELS } from '../../lib/constants';
import { useMeasureSources, usePreviewMeasure } from '../../hooks/useAccumulators';
import type { Accumulator, MeasureSource, SourceColumn } from '../../types/accumulator';
import { Input } from '../common/Input';
import { TextArea } from '../common/TextArea';
import { Select } from '../common/Select';
import { Button } from '../common/Button';
import { LoadingSpinner } from '../common/LoadingSpinner';
import { MeasurePreview } from './MeasurePreview';

interface AccumulatorFormProps {
  defaultValues?: Accumulator;
  /** A measure to start from without its id (Copy). */
  copyFrom?: Accumulator;
  isEditing?: boolean;
  onSubmit: (data: AccumulatorFormValues) => void;
  loading?: boolean;
  /** Shown under the heading when editing: the build status chip and Rebuild. */
  status?: ReactNode;
}

const NUMERIC_TYPES = new Set(['SUM', 'AVG', 'MIN', 'MAX', 'LAST']);
// Bookkeeping columns of the event tables; never something to aggregate or split by.
const EVENT_SYSTEM_COLUMNS = new Set(['event_id', 'timestamp', 'source', 'data', 'ingested_at']);

const card = {
  background: 'var(--c-bg-card)', borderRadius: 12, border: '1px solid var(--c-border)',
  padding: 24, marginBottom: 16,
};
const h3 = { fontSize: 16, fontWeight: 600, color: 'var(--c-text)', marginBottom: 4 };
const hint = { fontSize: 12, color: 'var(--c-text-muted)', marginBottom: 16 };
const colHead = {
  flex: 1, fontSize: 11, fontWeight: 500, color: 'var(--c-text-muted)',
  textTransform: 'uppercase' as const, letterSpacing: '0.04em',
};
const removeBtn = {
  padding: 8, borderRadius: 8, border: 'none', background: 'transparent', cursor: 'pointer',
  color: 'var(--c-text-label)',
};

function isDateType(t: string | undefined) {
  if (!t) return false;
  const inner = t.replace(/^(Nullable|LowCardinality)\((.*)\)$/, '$2').replace(/^(Nullable|LowCardinality)\((.*)\)$/, '$2');
  return inner === 'Date' || inner === 'Date32';
}

function options(cols: SourceColumn[]) {
  return cols.map((c) => ({ value: c.name, label: `${c.name}  (${c.type})` }));
}

function Section({ title, description, children }: { title: string; description?: string; children: ReactNode }) {
  return (
    <div style={card}>
      <h3 style={h3}>{title}</h3>
      {description ? <p style={hint}>{description}</p> : <div style={{ height: 12 }} />}
      {children}
    </div>
  );
}

export function AccumulatorForm({ defaultValues, copyFrom, isEditing, onSubmit, loading, status }: AccumulatorFormProps) {
  const sourcesQuery = useMeasureSources();
  const previewMutation = usePreviewMeasure();
  const sources: MeasureSource[] = useMemo(() => sourcesQuery.data ?? [], [sourcesQuery.data]);
  const views = sources.filter((s) => s.kind === 'view');
  const events = sources.filter((s) => s.kind === 'event');

  const initial = defaultValues
    ? toFormValues(defaultValues)
    : copyFrom ? { ...toFormValues(copyFrom), id: '', display_name: `${copyFrom.display_name} (copy)` } : EMPTY_MEASURE;

  const { register, control, handleSubmit, watch, setValue, trigger, getValues, formState: { errors } } =
    useForm<AccumulatorFormValues>({ resolver: zodResolver(accumulatorSchema), defaultValues: initial });

  const eventRows = useFieldArray({ control, name: 'event_sources' });
  const breakdownRows = useFieldArray({ control, name: 'group_by' });

  const source = watch('source');
  const type = watch('type');
  const timeColumn = watch('time_column');
  const eventSources = watch('event_sources');
  const isEvent = source === 'event';
  const view = isEvent ? undefined : views.find((v) => `view:${v.name}` === source);

  const eventColumns = (name: string) =>
    (events.find((e) => e.name === name)?.columns ?? []).filter((c) => !EVENT_SYSTEM_COLUMNS.has(c.name));

  // Columns a breakdown or filter can use: the view's, or those every chosen event type shares.
  const sharedColumns: SourceColumn[] = useMemo(() => {
    if (!isEvent) return view?.columns ?? [];
    const chosen = eventSources.map((s) => s.event_type).filter(Boolean);
    if (chosen.length === 0) return [];
    const lists = chosen.map(eventColumns);
    return lists[0].filter((c) => lists.every((l) => l.some((x) => x.name === c.name)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isEvent, view, JSON.stringify(eventSources), events.length]);

  const valueColumns = (cols: SourceColumn[]) => (NUMERIC_TYPES.has(type) ? cols.filter((c) => c.numeric) : cols);
  const timeType = view?.columns.find((c) => c.name === timeColumn)?.type;
  const dateOnly = !isEvent && isDateType(timeType);

  // A Date column has no time of day: the measure is daily, whatever was chosen.
  useEffect(() => {
    if (dateOnly) setValue('detail_level', '1d');
  }, [dateOnly, setValue]);
  // 1 minute is for events only.
  useEffect(() => {
    if (!isEvent && getValues('detail_level') === '1m') setValue('detail_level', '1h');
  }, [isEvent, getValues, setValue]);

  async function runPreview() {
    if (!(await trigger())) return;
    previewMutation.mutate(toPayload(getValues()));
  }

  const sourceError = errors.source?.message
    || (sourcesQuery.isError ? `Sources could not be loaded: ${(sourcesQuery.error as Error).message}` : undefined);
  const detailOptions = (isEvent ? ['1m', '15m', '1h', '1d'] : ['15m', '1h', '1d'])
    .map((d) => ({ value: d, label: DETAIL_LEVEL_LABELS[d] }));

  return (
    <form onSubmit={handleSubmit(onSubmit)}>
      <Section title="Measure" description="One number from one source. Saving builds the view kv_<id> that Beacon and Power BI read.">
        {status && <div style={{ marginBottom: 16 }}>{status}</div>}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <Input label="ID" error={errors.id?.message} {...register('id')} placeholder="e.g. shipped_qty"
                 disabled={isEditing} style={isEditing ? { opacity: 0.6 } : undefined} />
          <Input label="Name" error={errors.display_name?.message} {...register('display_name')} placeholder="e.g. Shipped Qty" />
          <Select label="Aggregate" error={errors.type?.message} {...register('type')}
                  options={ACCUMULATOR_TYPES.map((t) => ({ value: t, label: AGGREGATE_LABELS[t] }))} />
        </div>
      </Section>

      <Section title="Source" description="Where the rows come from, which column to aggregate, and which date places a row in time.">
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <div>
            <label htmlFor="measure-source" style={{ ...colHead, display: 'block', marginBottom: 4 }}>Source</label>
            <select id="measure-source" {...register('source')} disabled={sourcesQuery.isLoading}
                    style={{ display: 'block', width: '100%', padding: '8px 12px', borderRadius: 8, fontSize: 13,
                             border: sourceError ? '1.5px solid #ef4444' : '1.5px solid var(--c-border)',
                             background: 'var(--c-bg-input)', color: 'var(--c-text)', fontFamily: 'inherit' }}>
              <option value="">{sourcesQuery.isLoading ? 'Loading sources…' : 'Choose a source'}</option>
              <optgroup label="Replica views">
                {views.map((v) => <option key={v.name} value={`view:${v.name}`}>{v.name}</option>)}
              </optgroup>
              <optgroup label="Events">
                <option value="event">Event types…</option>
              </optgroup>
            </select>
            {sourceError && <p style={{ marginTop: 4, fontSize: 12, color: '#ef4444' }}>{sourceError}</p>}
          </div>

          {isEvent && (
            <div>
              <div className="flex" style={{ gap: 8, marginBottom: 6 }}>
                <div style={colHead}>Event type</div>
                {type !== 'COUNT' && <div style={colHead}>Field</div>}
                <div style={{ width: 32 }} />
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                {eventRows.fields.map((row, i) => (
                  <div key={row.id} className="flex items-start" style={{ gap: 8 }}>
                    <div style={{ flex: 1 }}>
                      <Select options={events.map((e) => ({ value: e.name, label: e.label }))} placeholder="Choose an event type"
                              error={errors.event_sources?.[i]?.event_type?.message} {...register(`event_sources.${i}.event_type`)} />
                    </div>
                    {type !== 'COUNT' && (
                      <div style={{ flex: 1 }}>
                        <Select options={options(valueColumns(eventColumns(eventSources[i]?.event_type ?? '')))}
                                placeholder="Choose a field" error={errors.event_sources?.[i]?.field?.message}
                                {...register(`event_sources.${i}.field`)} />
                      </div>
                    )}
                    <button type="button" aria-label="Remove event type" onClick={() => eventRows.remove(i)} style={removeBtn}>
                      <X style={{ width: 16, height: 16 }} />
                    </button>
                  </div>
                ))}
              </div>
              {errors.event_sources?.message && <p style={{ marginTop: 4, fontSize: 12, color: '#ef4444' }}>{errors.event_sources.message}</p>}
              <Button type="button" variant="ghost" size="sm" style={{ marginTop: 10 }}
                      onClick={() => eventRows.append({ event_type: '', field: '' })}>
                <Plus style={{ width: 14, height: 14 }} /> Add event type
              </Button>
            </div>
          )}

          {!isEvent && view && (
            <>
              {type !== 'COUNT' && (
                <Select label={NUMERIC_TYPES.has(type) ? 'Column (numeric)' : 'Column'} placeholder="Choose a column"
                        options={options(valueColumns(view.columns))} error={errors.value_column?.message}
                        {...register('value_column')} />
              )}
              <Select label="Date column" placeholder="Choose a date or time column"
                      options={options(view.columns.filter((c) => c.temporal))} error={errors.time_column?.message}
                      {...register('time_column')} />
            </>
          )}

          <div>
            <Select label="Detail level" options={detailOptions} disabled={dateOnly}
                    error={errors.detail_level?.message} {...register('detail_level')} />
            <p style={{ marginTop: 4, fontSize: 12, color: 'var(--c-text-label)' }}>
              {dateOnly ? 'Fixed to Day: the date column has no time of day.'
                        : 'The finest bucket a card can show. Hour suits most measures.'}
            </p>
          </div>
        </div>
      </Section>

      <Section title="Filter" description="Optional. Which rows count, e.g. shipped_qty > 0 AND warehouse_code = '01'. Use =, !=, <, <=, >, >=, IN (...), AND, OR, NOT.">
        <TextArea error={errors.filter?.message} {...register('filter')} rows={2} placeholder="e.g. shipped_qty > 0"
                  style={{ fontFamily: 'monospace', fontSize: 12 }} />
        {sharedColumns.length > 0 && (
          <p style={{ marginTop: 6, fontSize: 11, color: 'var(--c-text-label)' }}>
            Columns: {sharedColumns.map((c) => c.name).join(', ')}
          </p>
        )}
      </Section>

      <Section title="Breakdowns" description="Columns a card or report can split this measure by. 'Show as' renames it, so two measures from different sources can share a breakdown such as warehouse_code.">
        {breakdownRows.fields.length > 0 && (
          <div className="flex" style={{ gap: 8, marginBottom: 6 }}>
            <div style={colHead}>Column</div>
            <div style={colHead}>Show as (optional)</div>
            <div style={{ width: 32 }} />
          </div>
        )}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          {breakdownRows.fields.map((row, i) => (
            <div key={row.id} className="flex items-start" style={{ gap: 8 }}>
              <div style={{ flex: 1 }}>
                <Select options={options(sharedColumns)} placeholder="Choose a column"
                        error={errors.group_by?.[i]?.field?.message} {...register(`group_by.${i}.field`)} />
              </div>
              <div style={{ flex: 1 }}>
                <Input placeholder="e.g. warehouse_code" error={errors.group_by?.[i]?.as?.message} {...register(`group_by.${i}.as`)} />
              </div>
              <button type="button" aria-label="Remove breakdown" onClick={() => breakdownRows.remove(i)} style={removeBtn}>
                <X style={{ width: 16, height: 16 }} />
              </button>
            </div>
          ))}
        </div>
        <Button type="button" variant="ghost" size="sm" style={{ marginTop: 10 }}
                onClick={() => breakdownRows.append({ field: '', as: '' })} disabled={sharedColumns.length === 0}>
          <Plus style={{ width: 14, height: 14 }} /> Add breakdown
        </Button>
      </Section>

      <Section title="Options">
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <label className="flex items-start" style={{ gap: 10, cursor: 'pointer' }}>
            <input type="checkbox" {...register('is_snapshot')} style={{ marginTop: 3 }} />
            <span>
              <span style={{ fontSize: 13, color: 'var(--c-text)' }}>Snapshot</span>
              <span style={{ display: 'block', fontSize: 12, color: 'var(--c-text-muted)' }}>
                For stock-type sources: take the latest date in a period, not the sum across dates.
              </span>
            </span>
          </label>
          <div className="flex" style={{ gap: 12, flexWrap: 'wrap' }}>
            <div style={{ flex: 2, minWidth: 220 }}>
              <Select label="Pre-aggregate" {...register('preaggregate')} options={[
                { value: 'auto', label: 'Automatic (recommended): when a metric uses it' },
                { value: 'on', label: 'Always' },
                { value: 'off', label: 'Never: always read the source live' },
              ]} />
              {defaultValues && (
                <p style={{ marginTop: 4, fontSize: 12, color: 'var(--c-text-label)' }}>
                  Currently {defaultValues.effective_preaggregate ? 'pre-aggregated' : 'served as a live view'}.
                </p>
              )}
            </div>
            <div style={{ flex: 1, minWidth: 140 }}>
              <Input label="Refresh every (min)" inputMode="numeric" error={errors.refresh_minutes?.message}
                     placeholder={watch('detail_level') === '1d' ? '60' : '2'} {...register('refresh_minutes')} />
            </div>
          </div>
        </div>
      </Section>

      <Section title="About" description="Shown in the catalogue Power BI and other tools read.">
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <div className="flex" style={{ gap: 12, flexWrap: 'wrap' }}>
            <div style={{ flex: 2, minWidth: 200 }}><Input label="Owner" {...register('owner')} placeholder="Who answers questions about it" /></div>
            <div style={{ flex: 1, minWidth: 140 }}><Input label="Standard reference" error={errors.standard_ref?.message} {...register('standard_ref')} placeholder="e.g. M-073 or M-001/M-044" /></div>
          </div>
          <TextArea label="Definition" {...register('definition')} rows={2} placeholder="In plain words: what is counted, and when" />
          {defaultValues && (
            <p style={{ fontSize: 12, color: 'var(--c-text-label)', margin: 0 }}>
              Version {defaultValues.definition_version}
              {defaultValues.changed_at ? `, last changed ${new Date(defaultValues.changed_at).toLocaleDateString()}` : ''}.
              The version goes up when a change alters the numbers.
            </p>
          )}
        </div>
      </Section>

      {(previewMutation.data || previewMutation.isError || previewMutation.isPending) && (
        <Section title="Preview">
          {previewMutation.isPending && <LoadingSpinner />}
          {previewMutation.isError && <p style={{ fontSize: 13, color: '#dc2626', margin: 0 }}>{(previewMutation.error as Error).message}</p>}
          {previewMutation.data && !previewMutation.isPending && <MeasurePreview preview={previewMutation.data} />}
        </Section>
      )}

      <div className="flex" style={{ position: 'sticky', bottom: 0, background: 'var(--c-bg)', paddingTop: 16, gap: 8 }}>
        <Button type="button" variant="secondary" onClick={runPreview} loading={previewMutation.isPending}>
          <Eye style={{ width: 15, height: 15 }} /> Preview
        </Button>
        <Button type="submit" loading={loading} style={{ flex: 1 }}>
          {isEditing ? 'Save and rebuild' : 'Create measure'}
        </Button>
      </div>
    </form>
  );
}
